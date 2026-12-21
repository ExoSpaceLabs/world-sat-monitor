"use client";
import {useEffect,useMemo,useState} from "react";
import {useLiveContacts} from "../ground-stations/useLiveContacts";
import type {ContactRenderFrame} from "../../domain/contact";
import type {GroundStation} from "../../domain/ground-station";
import {timelineRows,type TimelineRow,type TimelineSegment} from "../../domain/contact-timeline";

type Props={
  stations:GroundStation[];stationsLoaded:boolean;
  frame:ContactRenderFrame|null;names:{id:number;name:string}[];
  selectedSatellite:number|null;onSatellite:(id:number)=>void;
  selectedStation:number|null;onStation:(id:number|null)=>void;
  start:number|null;end:number|null;cursor:number|null;onSeek:(at:number)=>void;
};
const MAX_ROWS=200;
function utc(ms:number){return new Date(ms).toISOString().replace("T"," ").replace(".000Z"," UTC");}
function rowText(row:TimelineRow){
  if(row.status!=="ready")return row.status;
  if(!row.segments.some(s=>s.kind==="covered"))return row.segments.some(s=>s.kind==="stale")?"Stale coverage":"No coverage in window";
  return row.segments.some(s=>s.kind==="visible")?"Visibility intervals":"No visibility in covered time";
}
export function ContactTimeline({stations,stationsLoaded,frame,names,selectedSatellite,onSatellite,selectedStation,onStation,start,end,cursor,onSeek}:Props){
  const enabled=useMemo(()=>stations.filter(s=>s.enabled).sort((a,b)=>a.name.localeCompare(b.name)),[stations]);
  const candidates=frame?.objects.filter(o=>o.runId!==null)??[];
  const satellite=candidates.find(o=>o.id===selectedSatellite)??candidates[0]??null;
  const station=enabled.find(s=>s.id===selectedStation);
  const scopeStations=station?[station]:enabled.length<=MAX_ROWS?enabled:[];
  const queryFrame=frame&&satellite?{...frame,objects:[satellite]}:null;
  const data=useLiveContacts(scopeStations,queryFrame,scopeStations.length>0&&Boolean(queryFrame),true);
  const [wallTime,setWallTime]=useState(0);
  useEffect(()=>{
    const tick=()=>setWallTime(Date.now());
    const initial=window.setTimeout(tick,0);
    const interval=window.setInterval(tick,15000);
    return ()=>{window.clearTimeout(initial);window.clearInterval(interval);};
  },[]);
  const rows=start!==null&&end!==null?timelineRows(scopeStations,data.products,satellite?.id??null,satellite?.runId??null,start,end,wallTime||Date.parse(data.products?.generated_at??"")):[];
  const [detail,setDetail]=useState<{stationId:number;runId:string;segment:TimelineSegment}|null>(null);
  const selectedRow=detail?rows.find(r=>r.station.id===detail.stationId&&r.run?.run_id===detail.runId&&r.segments.some(s=>s.kind==="visible"&&s.start===detail.segment.start&&s.end===detail.segment.end)):undefined;
  const selectedSegment=selectedRow&&detail?detail.segment:null;
  const cursorOffset=start!==null&&end!==null&&cursor!==null&&cursor>=start&&cursor<=end?(cursor-start)/(end-start)*100:null;
  const status=!stationsLoaded?"Loading ground stations…":!enabled.length?"No enabled ground stations.":!satellite?"No orbital run available for this selection.":!scopeStations.length?"Select one station to stay within the contact query budget.":!data.capability?"Checking prediction service…":!data.capability.available?"Contact prediction unavailable: "+(data.capability.reason??"Unsupported environment"):data.productError?"Contact products unavailable: "+data.productError:!data.admission?"Loading contact allocation…":!data.scope?"Selected satellite is outside contact allocation or has no usable orbital state.":!data.products?"Loading contact products…":"Backend geometric predictions · not RF-verified";
  return <section className="contact-timeline" aria-label="Geometric contact timeline">
    <div className="contact-timeline-filters">
      <label>Satellite <select aria-label="Contact timeline satellite" value={satellite?.id??""} disabled={!candidates.length} onChange={e=>onSatellite(Number(e.target.value))}>
        {!candidates.length&&<option value="">Unavailable</option>}{candidates.map(o=><option key={o.id} value={o.id}>{names.find(n=>n.id===o.id)?.name??`Satellite ${o.id}`}</option>)}
      </select></label>
      <label>Ground station <select aria-label="Contact timeline station" value={station?.id??""} onChange={e=>onStation(e.target.value?Number(e.target.value):null)} disabled={!enabled.length}>
        <option value="">{enabled.length<=MAX_ROWS?"All enabled stations":"Choose one station"}</option>{enabled.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}
      </select></label>
    </div>
    <p role="status" className="analysis-muted">{status}</p>
    <div className="timeline-legend"><span><i className="timeline-swatch visible"/> Geometric visibility</span><span><i className="timeline-swatch covered"/> Covered, not visible</span><span><i className="timeline-swatch unavailable"/> Unavailable</span><span><i className="timeline-swatch stale"/> Stale</span></div>
    {start!==null&&end!==null&&rows.length>0&&<div className="timeline-scroll">
      <div className="timeline-row timeline-axis"><span>Ground station / source</span><div><time>{utc(start)}</time><time>{utc(end)}</time></div></div>
      {rows.map(row=><div key={row.station.id} className="timeline-row" data-timeline-station={row.station.id} data-timeline-status={row.status}>
        <div className="timeline-label"><strong>{row.station.name}</strong><small>{rowText(row)}{row.run?(row.synthetic?" · synthetic fixture":" · predicted"):""}</small></div>
        <div className="timeline-track" aria-label={`Contact coverage for ${row.station.name}`}>
          {row.segments.map((seg,i)=>{
            const style={left:`${(seg.start-start)/(end-start)*100}%`,width:`${(seg.end-seg.start)/(end-start)*100}%`};
            return seg.kind==="visible"?<button type="button" key={i} className="timeline-segment visible" style={style} aria-label={`Visibility ${row.station.name} ${utc(seg.start)} to ${utc(seg.end)}`} onClick={()=>{setDetail({stationId:row.station.id,runId:row.run!.run_id,segment:seg});onSeek(Math.floor((seg.start+seg.end)/2));}}/>:<span key={i} className={`timeline-segment ${seg.kind}`} style={style} title={`${seg.kind} ${utc(seg.start)} to ${utc(seg.end)}`}/>;
          })}
          {cursorOffset!==null&&<span className="timeline-shared-cursor" style={{left:`${cursorOffset}%`}}/>}
        </div>
      </div>)}
    </div>}
    {selectedRow&&selectedSegment&&<section className="timeline-details" aria-label="Selected contact interval"><strong>{selectedRow.station.name} · {selectedRow.synthetic?"Synthetic fixture":"Predicted geometric visibility"}</strong><p>Visible within displayed window: {utc(selectedSegment.start)} — {utc(selectedSegment.end)}</p><small>Source run: {selectedRow.run?.run_id} · not RF-verified</small></section>}
  </section>;
}
