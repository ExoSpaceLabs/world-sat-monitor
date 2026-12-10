import type {GroundStation} from "./ground-station";

type Vec = [number,number,number];
export type ConePoint = {lat:number;lon:number;heightM:number};
export const MAX_RENDERED_CONES=64;
const A=6378137, F=1/298.257223563, B=A*(1-F), E2=F*(2-F);
const DEG=Math.PI/180;
const RING=48, SPOKES=12, STEPS=8;
const normLon=(lon:number)=>((lon+180)%360+360)%360-180;

export function stationFrame(station:Pick<GroundStation,"latitude_deg"|"longitude_deg"|"altitude_m">) {
  const phi=station.latitude_deg*DEG, lambda=station.longitude_deg*DEG;
  const s=Math.sin(phi), c=Math.cos(phi), sl=Math.sin(lambda), cl=Math.cos(lambda);
  const n=A/Math.sqrt(1-E2*s*s);
  const origin:Vec=[(n+station.altitude_m)*c*cl,(n+station.altitude_m)*c*sl,(n*(1-E2)+station.altitude_m)*s];
  const east:Vec=[-sl,cl,0],north:Vec=[-s*cl,-s*sl,c],up:Vec=[c*cl,c*sl,s];
  return {origin,east,north,up};
}
export function rayPointEcef(frame:ReturnType<typeof stationFrame>,azimuthDeg:number,elevationDeg:number,distanceM:number):Vec {
  const az=azimuthDeg*DEG,el=elevationDeg*DEG;
  const e=distanceM*Math.cos(el)*Math.sin(az),n=distanceM*Math.cos(el)*Math.cos(az),u=distanceM*Math.sin(el);
  return frame.origin.map((v,i)=>v+e*frame.east[i]+n*frame.north[i]+u*frame.up[i]) as Vec;
}
export function ecefToConePoint([x,y,z]:Vec):ConePoint {
  const p=Math.hypot(x,y);
  if(p<1e-6)return {lat:z>=0?90:-90,lon:0,heightM:Math.abs(z)-B};
  const lon=normLon(Math.atan2(y,x)/DEG);
  let lat=Math.atan2(z,p*(1-E2));
  for(let i=0;i<12;i++){
    const s=Math.sin(lat),n=A/Math.sqrt(1-E2*s*s);
    const next=Math.atan2(z+E2*n*s,p);
    if(Math.abs(next-lat)<1e-13){lat=next;break;}
    lat=next;
  }
  const sin=Math.sin(lat),cos=Math.cos(lat),n=A/Math.sqrt(1-E2*sin*sin);
  // Dot product with the geodetic normal avoids division by cos(latitude).
  return {lat:lat/DEG,lon,heightM:p*cos+z*sin-n*(1-E2*sin*sin)};
}
export function coneSegments(station:GroundStation,rangeKm:number):Array<[ConePoint,ConePoint]>{
  const frame=stationFrame(station),el=station.min_elevation_deg,range=Math.min(5000,Math.max(100,rangeKm))*1000;
  const apex={lat:station.latitude_deg,lon:normLon(station.longitude_deg),heightM:station.altitude_m};
  const point=(az:number,fraction:number)=>fraction===0?apex:ecefToConePoint(rayPointEcef(frame,az,el,range*fraction));
  const result:Array<[ConePoint,ConePoint]>=[];
  // A 90 degree mask degenerates into a single zenith ray.
  if(el<90){
    for(let i=0;i<RING;i++)result.push([point(i*360/RING,1),point((i+1)*360/RING,1)]);
  }
  for(let i=0;i<(el===90?1:SPOKES);i++){
    for(let j=0;j<STEPS;j++)result.push([point(i*360/SPOKES,j/STEPS),point(i*360/SPOKES,(j+1)/STEPS)]);
  }
  return result;
}
type MercatorPoint=Vec;
const mercator=(p:ConePoint):MercatorPoint=>{
  // A finite near-pole latitude retains the globe's polar position. The flat
  // projection is clipped separately at its finite Mercator world boundary.
  const phi=Math.min(89.999999,Math.max(-89.999999,p.lat))*DEG;
  return [(normLon(p.lon)+180)/360,(1-Math.asinh(Math.tan(phi))/Math.PI)/2,Math.max(0,p.heightM)];
};
function clipTile(a:Vec,b:Vec):[Vec,Vec]|null{
  let lo=0,hi=1;
  for(let i=0;i<2;i++){
    const delta=b[i]-a[i];
    if(Math.abs(delta)<1e-12){if(a[i]<0||a[i]>1)return null;continue;}
    const v0=(0-a[i])/delta,v1=(1-a[i])/delta;
    lo=Math.max(lo,Math.min(v0,v1));hi=Math.min(hi,Math.max(v0,v1));
    if(lo>hi)return null;
  }
  const at=(t:number)=>a.map((v,i)=>v+t*(b[i]-v)) as Vec;
  return [at(lo),at(hi)];
}
export function selectConeStations(stations:GroundStation[],stationId:number|null){
  const enabled=stations.filter(s=>s.enabled&&(stationId===null||s.id===stationId));
  return {stations:enabled.slice(0,MAX_RENDERED_CONES),total:enabled.length};
}
export function buildConeGeometry(stations:GroundStation[],rangeKm:number,extent:number){
  const globe:number[]=[],flat:number[]=[];
  const append=(out:number[],a:Vec,b:Vec)=>out.push(a[0]*extent,a[1]*extent,a[2],b[0]*extent,b[1]*extent,b[2]);
  for(const station of stations.filter(s=>s.enabled).slice(0,MAX_RENDERED_CONES)){
    for(const [left,right] of coneSegments(station,rangeKm)){
      const a=mercator(left),b=mercator(right);
      // Globe projects each endpoint independently in periodic sphere space.
      append(globe,a,b);
      // Flat Mercator splits a dateline crossing into two short edge segments.
      if(b[0]-a[0]>0.5)b[0]-=1;
      else if(b[0]-a[0]<-0.5)b[0]+=1;
      for(const offset of [-1,0,1]){
        const clipped=clipTile([a[0]+offset,a[1],a[2]],[b[0]+offset,b[1],b[2]]);
        if(clipped)append(flat,...clipped);
      }
    }
  }
  return {globe:new Float32Array(globe),flat:new Float32Array(flat)};
}
