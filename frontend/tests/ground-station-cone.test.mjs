import test from "node:test";
import assert from "node:assert/strict";
import {selectShownStations} from "../app/domain/ground-station.ts";
import {stationFrame,rayPointEcef,ecefToConePoint,coneSegments,sectorTriangles,buildConeGeometry,selectConeStations,MAX_RENDERED_CONES,sectorExtent} from "../app/domain/ground-station-cone.ts";
const station=(lat=0,lon=0,el=10)=>({id:1,name:"QA",latitude_deg:lat,longitude_deg:lon,altitude_m:0,min_elevation_deg:el,max_range_km:1000,enabled:true});
const close=(a,b,tol=1e-6)=>assert.ok(Math.abs(a-b)<tol,`${a} vs ${b}`);
test("WGS84 reference equator and pole, ENU slant range and elevation",()=>{
  const f=stationFrame(station());
  close(f.origin[0],6378137);close(f.origin[1],0);close(f.origin[2],0);
  close(stationFrame(station(90)).origin[2],6356752.314245,1e-5);
  const point=rayPointEcef(f,90,30,1e6);
  close(point[0]-f.origin[0],500000);close(point[1],866025.403784,1e-5);close(point[2],0);
  const zenith=ecefToConePoint(rayPointEcef(f,0,90,1e6));
  close(zenith.lat,0);close(zenith.lon,0);close(zenith.heightM,1e6);
  for(const lat of [-90,-85,45,90]){
    const f=stationFrame({...station(lat,179),altitude_m:123});
    const p=ecefToConePoint(f.origin);close(p.lat,lat);close(p.heightM,123,1e-5);
  }
});
test("mask geometry, range, and zenith degeneracy",()=>{
  const low=coneSegments(station(0,0,10),1000),high=coneSegments(station(0,0,60),1000);
  assert.equal(low.length,48);assert.equal(high.length,48);
  assert.ok(sectorTriangles(station(0,0,10),1000).length>0);
  assert.equal(sectorTriangles(station(0,0,90),1000).length,0);
  const vertices=sectorTriangles(station(0,0,0),1000).flat();
  assert.ok(vertices.some(v=>Math.abs(v.point.heightM-1e6)<1e-5), "hemisphere includes full zenith range");
  assert.ok(vertices.some(v=>v.fraction===0)&&vertices.some(v=>v.fraction===1));
  assert.ok(high[0][0].heightM>low[0][0].heightM);
  assert.ok(coneSegments(station(0,0,10),2000)[0][0].heightM>low[0][0].heightM);
  assert.equal(coneSegments(station(0,0,90),1000).length,8);
});
test("polar and dateline vertices finite; Mercator segments clipped to world edges",()=>{
  for(const s of [station(0,179),station(90,0),station(-90,180),station(85,-179)]){
    const g=buildConeGeometry([{...s,max_range_km:5000}],8192);
    assert.ok(g.globe.length>0);
    for(const values of [g.globe,g.flat,g.globeSurface,g.flatSurface])assert.ok([...values].every(Number.isFinite));
    for(let i=0;i<g.flatSurface.length;i+=4){
      assert.ok(g.flatSurface[i]>=-0.001&&g.flatSurface[i]<=8192.001);
      assert.ok(g.flatSurface[i+1]>=-0.001&&g.flatSurface[i+1]<=8192.001);
      assert.ok(g.flatSurface[i+3]>=0&&g.flatSurface[i+3]<=1);
    }
    for(let i=0;i<g.flat.length;i+=8){
      for(const j of [i,i+1,i+4,i+5])assert.ok(g.flat[j]>=-0.001&&g.flat[j]<=8192.001);
      assert.ok(Math.abs(g.flat[i]-g.flat[i+4])<=4096);
    }
  }
});
test("selection and render budget never include disabled stations",()=>{
  const many=Array.from({length:MAX_RENDERED_CONES+4},(_,i)=>({...station(),id:i,enabled:i!==0}));
  const selected=selectConeStations(many,[]);
  assert.equal(selected.total,MAX_RENDERED_CONES+3);assert.equal(selected.stations.length,MAX_RENDERED_CONES);
  assert.ok(selectConeStations(many,[1]).stations.every(s=>s.id!==1));
  assert.equal(selectConeStations(many,[1]).total,MAX_RENDERED_CONES+2);
  assert.equal(buildConeGeometry([{...station(),enabled:false}],8192).globe.length,0);
});

test("each station uses its own slant range",()=>{
  const a=buildConeGeometry([{...station(),max_range_km:1000}],8192);
  const b=buildConeGeometry([{...station(),max_range_km:3000}],8192);
  assert.ok(b.globeSurface.filter((_,i)=>i%4===2).reduce((a,b)=>Math.max(a,b),0)>a.globeSurface.filter((_,i)=>i%4===2).reduce((a,b)=>Math.max(a,b),0)*2.9);
});

test("unlimited and long-range sectors clip only display geometry, with no rim or cap",()=>{
  const unlimited={...station(),max_range_km:null};
  const long={...station(),max_range_km:35786};
  assert.deepEqual(sectorExtent(unlimited,5000),{rangeKm:5000,closed:false});
  assert.deepEqual(sectorExtent(long,5000),{rangeKm:5000,closed:false});
  assert.deepEqual(sectorExtent({...station(),max_range_km:5000},5000),{rangeKm:5000,closed:true});
  const open=buildConeGeometry([unlimited],8192,5000),bounded=buildConeGeometry([{...station(),max_range_km:5000}],8192,5000);
  assert.equal(open.globe.length,0);assert.ok(bounded.globe.length>0);
  assert.ok(open.globeSurface.length<bounded.globeSurface.length);
  assert.ok(open.globeSurface.some((v,i)=>i%4===3&&v===-1));
  assert.deepEqual(open.globeSurface,buildConeGeometry([long],8192,5000).globeSurface);
  const ray=buildConeGeometry([{...unlimited,min_elevation_deg:90}],8192,5000);
  assert.equal(ray.globe.length/4,16);assert.equal(ray.globeSurface.length,0);assert.equal(ray.globe.at(-1),-1);
  assert.equal(long.max_range_km,35786);
});

test("shown station scope is the independent parent gate for live contacts and cones",()=>{
  const records=[{...station(),id:1},{...station(),id:2},{...station(),id:3,enabled:false}];
  assert.deepEqual(selectShownStations(records,false,[]),[]);
  const shown=selectShownStations(records,true,[2]);
  assert.deepEqual(shown.map(s=>s.id),[1]);
  assert.deepEqual(selectConeStations(shown,[1]).stations,[]);
  // Hiding a volume does not remove its station from live contact eligibility.
  assert.deepEqual(shown.map(s=>s.id),[1]);
  assert.deepEqual(selectShownStations(records,true,[]).map(s=>s.id),[1,2]);
  assert.equal(records[1].enabled,true);
});
