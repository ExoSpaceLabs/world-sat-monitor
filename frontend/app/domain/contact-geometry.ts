import type {ContactLine} from "./contact";
import {EARTH_RADIUS_KM} from "./satellite.ts";

type Vec=[number,number,number];
const RAD=Math.PI/180, STEPS=16;
export type ContactPlacement="orbit"|"nadir";
export function contactPlacement(displayMode:"satellite"|"group",singleMode:"ground"|"orbit",groupMode:"nadir"|"orbit"):ContactPlacement{
  return displayMode==="satellite"?(singleMode==="ground"?"nadir":"orbit"):groupMode;
}
function surfaceArc(start:Vec,end:Vec):Vec[]{
  const norm=(v:Vec):Vec=>v.map(x=>x/Math.hypot(...v)) as Vec;
  if(Math.hypot(...end)<1e-9)return [];
  const a=norm(start),b=norm(end);
  const dot=Math.max(-1,Math.min(1,a.reduce((sum,v,i)=>sum+v*b[i],0)));
  const angle=Math.acos(dot),sine=Math.sin(angle);
  // Antipodal surface points cannot be a qualified physical contact.
  if(dot<0&&Math.abs(sine)<1e-9)return [];
  const steps=Math.max(1,Math.ceil(angle/RAD));
  return Array.from({length:steps+1},(_,i)=>{
    const t=i/steps;
    if(angle<1e-9)return a.map(x=>x*EARTH_RADIUS_KM) as Vec;
    const p=norm(a.map((x,j)=>x*Math.sin((1-t)*angle)/sine+b[j]*Math.sin(t*angle)/sine) as Vec);
    return p.map(x=>x*EARTH_RADIUS_KM) as Vec;
  });
}
// The display sphere uses geocentric satellite coordinates and geodetic station
// surface markers. Physics was already evaluated in WGS84 ECEF by the backend.
function anchor(lat:number,lon:number):Vec{
  const p=lat*RAD,l=lon*RAD,r=EARTH_RADIUS_KM;
  return [r*Math.cos(p)*Math.cos(l),r*Math.cos(p)*Math.sin(l),r*Math.sin(p)];
}
function mercator([x,y,z]:Vec):Vec{
  const lat=Math.max(-89.999999,Math.min(89.999999,Math.atan2(z,Math.hypot(x,y))/RAD))*RAD;
  const lon=Math.atan2(y,x);
  return [(lon/Math.PI+1)/2,(1-Math.asinh(Math.tan(lat))/Math.PI)/2,Math.max(0,Math.hypot(x,y,z)-EARTH_RADIUS_KM)*1000];
}
function clip(a:Vec,b:Vec):[Vec,Vec]|null{
  let lo=0,hi=1;
  for(let i=0;i<2;i++){
    const d=b[i]-a[i];
    if(Math.abs(d)<1e-12){if(a[i]<0||a[i]>1)return null;continue;}
    const v0=-a[i]/d,v1=(1-a[i])/d;
    lo=Math.max(lo,Math.min(v0,v1));hi=Math.min(hi,Math.max(v0,v1));
    if(lo>hi)return null;
  }
  const at=(t:number)=>a.map((v,i)=>v+t*(b[i]-v)) as Vec;
  return [at(lo),at(hi)];
}
export function buildContactGeometry(lines:ContactLine[],extent:number,placement:ContactPlacement="orbit"){
  const globe:number[]=[],flat:number[]=[];
  for(const line of lines){
    const start=anchor(line.station.lat,line.station.lon),end=line.target;
    if(![...start,...end].every(Number.isFinite))continue;
    const append=(out:number[],a:Vec,b:Vec)=>out.push(a[0]*extent,a[1]*extent,a[2],line.synthetic?1:0,b[0]*extent,b[1]*extent,b[2],line.synthetic?1:0);
    // Orbit: retain the physical straight 3D segment. Nadir: draw a
    // tessellated shortest surface arc to the same satellite's subpoint.
    // The projected arc represents contact membership, not RF path/range.
    let points:Vec[];
    if(placement==="nadir"){
      points=surfaceArc(start,end).map(v=>{const p=mercator(v);p[2]=0;return p;});
      for(let i=1;i<points.length;i++)append(globe,points[i-1],points[i]);
    }else{
      const a=mercator(start),b=mercator(end);
      append(globe,a,b);
      points=Array.from({length:STEPS+1},(_,i)=>mercator(start.map((v,j)=>v+(end[j]-v)*i/STEPS) as Vec));
    }
    // Both representations unwrap and clip flat-map segments at the seam.
    if(!points.length)continue;
    let prev=points[0];
    for(let i=1;i<points.length;i++){
      const p=points[i];
      const next=[...p] as Vec;
      if(next[0]-prev[0]>.5)next[0]-=1;
      else if(next[0]-prev[0]<-.5)next[0]+=1;
      for(const offset of [-1,0,1]){
        const segment=clip([prev[0]+offset,prev[1],prev[2]],[next[0]+offset,next[1],next[2]]);
        if(segment)append(flat,...segment);
      }
      prev=p;
    }
  }
  return {globe:new Float32Array(globe),flat:new Float32Array(flat),placement};
}
