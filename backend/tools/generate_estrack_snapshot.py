"""Explicit, non-CI source qualification and offline snapshot generation.

Requires SpiceyPy only on the generation workstation/qualification runner.
No runtime SPICE dependency or downloaded kernel is shipped with the app.
"""
from datetime import datetime, timezone
from hashlib import sha256
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.request import build_opener, HTTPRedirectHandler, Request

import spiceypy as spice

from app.estrack_catalogue import (
    CORE_ANTENNAS, SOURCE_URL, FRAME_URL, VERSION, SNAPSHOT, EstrackSnapshot,
)
from app.ground_station_visibility import WGS84_A_KM, WGS84_F

MAX_KERNEL_BYTES=131072
EPOCH_ET=0.0
# FK frame names match the explicit SPK body identities in version 0.7.
FRAME_NAMES={"399500":"KIRUNA1","399513":"KIRUNA2","399501":"KOUROU",
             "399505":"STA_MARIA","398990":"NEW_NORCIA","398991":"NNORCIA2",
             "398992":"NNORCIA3","399508":"CEBREROS","399512":"MALARGUE"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def download(url):
    with build_opener(NoRedirect()).open(Request(url,headers={
        "User-Agent":"WorldSatMonitor/1 (+https://github.com/ExoSpaceLabs/world-sat-monitor)"
    }), timeout=20) as response:
        data=response.read(MAX_KERNEL_BYTES+1)
    if not 0<len(data)<=MAX_KERNEL_BYTES:
        raise ValueError("unexpected source size")
    return data


def main():
    kernel=download(SOURCE_URL)
    frame=download(FRAME_URL)
    retrieved=datetime.now(timezone.utc)
    # Let CSPICE identify the binary: legacy SPKs can have NAIF/DAF
    # rather than DAF/SPK identification words. Reject non-SPK payloads.
    print(f"Source sizes: SPK={len(kernel)} FK={len(frame)}; "
          f"headers={kernel[:12]!r}, {frame[:12]!r}")
    if not frame.lstrip().startswith(b"KPL/FK"):
        raise ValueError("unexpected FK file type")
    fk=frame.decode("utf-8-sig")
    records=[]
    frames=set()
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/"estrack_v07.bsp"
        path.write_bytes(kernel)
        architecture,kind=spice.getfat(str(path))
        if (architecture,kind)!=("DAF","SPK"):
            raise ValueError(f"unexpected SPK format {architecture}/{kind}")
        available=set(spice.spkobj(str(path)))
        assert set(map(int,CORE_ANTENNAS))<=available, "core antenna missing from SPK"
        handle=spice.spklef(str(path))
        try:
            for body, (name, site, aliases) in CORE_ANTENNAS.items():
                target=int(body)
                _,descriptor,_=spice.spksfs(target,EPOCH_ET,256)
                target_id,center,ref_frame,kind,first,last,_,_=spice.spkuds(descriptor)
                # The FK explicitly defines EARTH_FIXED as an alias that can
                # be mapped to ITRF93 with identity rotation. Read native
                # segment state directly; do not invoke an inertial transform.
                frame_name=spice.frmnam(ref_frame)
                print(f"Descriptor {body}: target={target_id} center={center} frame={ref_frame}/{frame_name} type={kind} coverage={first},{last}")
                assert target_id==target and center==399
                assert ref_frame in (13000,10081), f"unsupported source frame {frame_name}"
                assert first<=EPOCH_ET<=last
                if ref_frame==10081:
                    assert "TKFRAME_EARTH_FIXED_RELATIVE = 'ITRF93'" in fk
                    assert re.search(r"TKFRAME_EARTH_FIXED_MATRIX\s*=\s*\(\s*1\s+0\s+0\s+0\s+1\s+0\s+0\s+0\s+1\s*\)",fk)
                frames.add(frame_name)
                actual_frame,state,actual_center=spice.spkpvn(handle,descriptor,EPOCH_ET)
                assert actual_frame==ref_frame and actual_center==center
                xyz=[float(v) for v in state[:3]]
                assert 6300<math.hypot(*xyz)<6500
                lon,lat,height=spice.recgeo(xyz,WGS84_A_KM,WGS84_F)
                lat,lon=math.degrees(lat),math.degrees(lon)
                # Independently compare orientation to the published FK.
                match=re.search(r"TKFRAME_"+FRAME_NAMES[body]+r"_TOPO_ANGLES\s*=\s*\(\s*([-+\d.]+)\s*,\s*([-+\d.]+)\s*,\s*180(?:\.0+)?\s*\)",fk)
                assert match, f"missing FK orientation for {body}"
                expected_lon=-float(match.group(1))
                expected_lat=90+float(match.group(2))
                assert abs(lat-expected_lat)<0.02 and abs((lon-expected_lon+180)%360-180)<0.02, f"FK mismatch for {body}"
                records.append(dict(naif_id=body,latitude_deg=lat,longitude_deg=lon,altitude_m=float(height)*1000,
                                    source_xyz_km=xyz))
                print(f"{body} {name}: SPK type={kind} {frame_name} coverage={first},{last}; "
                      f"WGS84 ellipsoid lat={lat:.8f} lon={lon:.8f} h={height*1000:.3f}m; FK cross-check PASS")
        finally:
            spice.spkuef(handle)
    assert len(frames)==1, "mixed source frames require explicit per-record provenance"
    snapshot=EstrackSnapshot(kernel_version=VERSION,kernel_sha256=sha256(kernel).hexdigest(),
        frame_sha256=sha256(frame).hexdigest(),retrieved_at=retrieved,epoch_et=EPOCH_ET,
        source_frame=next(iter(frames)),antennas=records)
    SNAPSHOT.parent.mkdir(parents=True,exist_ok=True)
    SNAPSHOT.write_text(snapshot.model_dump_json(indent=2)+"\n",encoding="utf-8")
    print("ESTRACK_SNAPSHOT_BEGIN")
    print(snapshot.model_dump_json())
    print("ESTRACK_SNAPSHOT_END")
    print(f"PASS: {len(records)} core antennas, identity, Earth-fixed frame/epoch, FK orientation and Cartesian roundtrip")


if __name__=="__main__":
    main()
