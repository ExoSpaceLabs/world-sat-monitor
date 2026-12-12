import type {ContactLine} from "./contact";
import {EARTH_RADIUS_KM} from "./satellite.ts";

type Vec=[number,number,number];
const RAD=Math.PI/180, STEPS=16;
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
export function buildContactGeometry(lines:ContactLine[],extent:number){
  const globe:number[]=[],flat:number[]=[];
  for(const line of lines){
    const start=anchor(line.station.lat,line.station.lon),end=line.target;
    if(![...start,...end].every(Number.isFinite))continue;
    const append=(out:number[],a:Vec,b:Vec)=>out.push(a[0]*extent,a[1]*extent,a[2],line.synthetic?1:0,b[0]*extent,b[1]*extent,b[2],line.synthetic?1:0);
    // Straight 3D segment between the displayed surface anchor and actual ECEF
    // satellite altitude. No nominal/display range clipping is performed.
    const a=mercator(start),b=mercator(end);
    append(globe,a,b);
    // Flat map: sample the same segment, unwrap and clip across antimeridian.
    let prev=a;
    for(let i=1;i<=STEPS;i++){
      const p=mercator(start.map((v,j)=>v+(end[j]-v)*i/STEPS) as Vec);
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
  return {globe:new Float32Array(globe),flat:new Float32Array(flat)};
}
