import type {GroundStation} from "./ground-station";

type Vec = [number,number,number];
export type ConePoint = {lat:number;lon:number;heightM:number};
export const MAX_RENDERED_CONES=64;
export const DEFAULT_RENDER_EXTENT_KM=5000;
export function sectorExtent(station:Pick<GroundStation,"max_range_km">,displayKm:number){
  const extent=Math.max(500,Math.min(10000,displayKm));
  const nominal=station.max_range_km;
  return {rangeKm:nominal===null?extent:Math.min(nominal,extent),closed:nominal!==null&&nominal<=extent};
}
const A=6378137, F=1/298.257223563, B=A*(1-F), E2=F*(2-F);
const DEG=Math.PI/180;
const RING=48, STEPS=8, ELEVATION_STEPS=12;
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
export function coneSegments(station:GroundStation,rangeKm:number,closed=true):Array<[ConePoint,ConePoint]>{
  const frame=stationFrame(station),el=station.min_elevation_deg,range=Math.max(1,rangeKm)*1000;
  const apex={lat:station.latitude_deg,lon:normLon(station.longitude_deg),heightM:station.altitude_m};
  const point=(az:number,fraction:number)=>fraction===0?apex:ecefToConePoint(rayPointEcef(frame,az,el,range*fraction));
  const result:Array<[ConePoint,ConePoint]>=[];
  // A 90 degree mask degenerates into a single zenith ray.
  if(el<90&&closed){
    for(let i=0;i<RING;i++)result.push([point(i*360/RING,1),point((i+1)*360/RING,1)]);
  }
  // Outline only the rim; a 90° sector is represented by a zenith ray.
  for(let i=0;i<(el===90?1:0);i++){
    for(let j=0;j<STEPS;j++)result.push([point(0,j/STEPS),point(0,(j+1)/STEPS)]);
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
function clipTile(a:SurfacePoint,b:SurfacePoint):[SurfacePoint,SurfacePoint]|null{
  let lo=0,hi=1;
  for(let i=0;i<2;i++){
    const delta=b[i]-a[i];
    if(Math.abs(delta)<1e-12){if(a[i]<0||a[i]>1)return null;continue;}
    const v0=(0-a[i])/delta,v1=(1-a[i])/delta;
    lo=Math.max(lo,Math.min(v0,v1));hi=Math.min(hi,Math.max(v0,v1));
    if(lo>hi)return null;
  }
  const at=(t:number)=>a.map((v,i)=>v+t*(b[i]-v)) as SurfacePoint;
  return [at(lo),at(hi)];
}
export function selectConeStations(stations:GroundStation[],hiddenIds:number[]){
  const hidden=new Set(hiddenIds);
  const enabled=stations.filter(s=>s.enabled&&!hidden.has(s.id));
  return {stations:enabled.slice(0,MAX_RENDERED_CONES),total:enabled.length};
}
// Each vertex carries normalized slant range so the renderer can fade the
// boundary surface with distance. No internal wireframe rays.
export type SectorVertex={point:ConePoint;fraction:number};
export function sectorTriangles(station:GroundStation,rangeKm:number,closed=true):Array<[SectorVertex,SectorVertex,SectorVertex]>{
  const el=station.min_elevation_deg;
  if(el>=90)return [];
  const frame=stationFrame(station),range=Math.max(1,rangeKm)*1000;
  const apex:SectorVertex={point:{lat:station.latitude_deg,lon:normLon(station.longitude_deg),heightM:station.altitude_m},fraction:0};
  const vertex=(az:number,elevation:number,fraction:number):SectorVertex=>fraction===0?apex:{
    point:ecefToConePoint(rayPointEcef(frame,az,elevation,range*fraction)),fraction};
  const result:Array<[SectorVertex,SectorVertex,SectorVertex]>=[];
  const quad=(a:SectorVertex,b:SectorVertex,c:SectorVertex,d:SectorVertex)=>result.push([a,b,c],[a,c,d]);
  // Cache polar grid vertices so adjacent patches share exactly the same geometry.
  const side=Array.from({length:STEPS+1},(_,j)=>Array.from({length:RING},(_,i)=>vertex(i*360/RING,el,j/STEPS)));
  const cap=closed?Array.from({length:ELEVATION_STEPS+1},(_,j)=>Array.from({length:RING},(_,i)=>vertex(i*360/RING,el+(90-el)*j/ELEVATION_STEPS,1))):[];
  for(let i=0;i<RING;i++){
    const next=(i+1)%RING;
    result.push([apex,side[1][i],side[1][next]]);
    for(let j=1;j<STEPS;j++)quad(side[j][i],side[j+1][i],side[j+1][next],side[j][next]);
    if(closed){
      for(let j=0;j<ELEVATION_STEPS-1;j++)quad(cap[j][i],cap[j][next],cap[j+1][next],cap[j+1][i]);
      result.push([cap[ELEVATION_STEPS-1][i],cap[ELEVATION_STEPS-1][next],cap[ELEVATION_STEPS][0]]);
    }
  }
  return result;
}
type SurfacePoint=[number,number,number,number];
function clipPolygon(input:SurfacePoint[],axis:0|1,bound:number,keepGreater:boolean):SurfacePoint[]{
  const out:SurfacePoint[]=[];
  const inside=(p:SurfacePoint)=>keepGreater?p[axis]>=bound:p[axis]<=bound;
  for(let i=0;i<input.length;i++){
    const a=input[i],b=input[(i+1)%input.length],ai=inside(a),bi=inside(b);
    if(ai)out.push(a);
    if(ai!==bi){
      const t=(bound-a[axis])/(b[axis]-a[axis]);
      out.push(a.map((v,j)=>v+t*(b[j]-v)) as SurfacePoint);
    }
  }
  return out;
}
export function buildConeGeometry(stations:GroundStation[],extent:number,displayKm=DEFAULT_RENDER_EXTENT_KM){
  const globe:number[]=[],flat:number[]=[],globeSurface:number[]=[],flatSurface:number[]=[];
  const append=(out:number[],a:SurfacePoint,b:SurfacePoint)=>out.push(a[0]*extent,a[1]*extent,a[2],a[3],b[0]*extent,b[1]*extent,b[2],b[3]);
  const appendSurface=(out:number[],vertices:SurfacePoint[])=>{
    for(const v of vertices)out.push(v[0]*extent,v[1]*extent,v[2],v[3]);
  };
  for(const station of stations.filter(s=>s.enabled).slice(0,MAX_RENDERED_CONES)){
    const {rangeKm,closed}=sectorExtent(station,displayKm);
    for(const [[left,right],index] of coneSegments(station,rangeKm,closed).map((segment,index)=>[segment,index] as const)){
      const a:SurfacePoint=[...mercator(left),closed?0:-index/STEPS],b:SurfacePoint=[...mercator(right),closed?0:-(index+1)/STEPS];
      append(globe,a,b);
      if(b[0]-a[0]>0.5)b[0]-=1;
      else if(b[0]-a[0]<-0.5)b[0]+=1;
      for(const offset of [-1,0,1]){
        const left:SurfacePoint=[a[0]+offset,a[1],a[2],a[3]],right:SurfacePoint=[b[0]+offset,b[1],b[2],b[3]];
        const clipped=clipTile(left,right);
        if(clipped)append(flat,...clipped);
      }
    }
    for(const triangle of sectorTriangles(station,rangeKm,closed)){
      // Negative fractional distances identify clipped/open surfaces in the shader.
      const points=triangle.map(v=>[...mercator(v.point),closed?v.fraction:-v.fraction] as SurfacePoint);
      appendSurface(globeSurface,points);
      const anchor=points[0][0];
      const unwrapped=points.map(v=>[v[0]-Math.round(v[0]-anchor),v[1],v[2],v[3]] as SurfacePoint);
      for(const offset of [-1,0,1]){
        let polygon=unwrapped.map(v=>[v[0]+offset,v[1],v[2],v[3]] as SurfacePoint);
        for(const [axis,bound,greater] of [[0,0,true],[0,1,false],[1,0,true],[1,1,false]] as const){
          polygon=clipPolygon(polygon,axis,bound,greater);
        }
        for(let i=1;i+1<polygon.length;i++)appendSurface(flatSurface,[polygon[0],polygon[i],polygon[i+1]]);
      }
    }
  }
  return {globe:new Float32Array(globe),flat:new Float32Array(flat),globeSurface:new Float32Array(globeSurface),flatSurface:new Float32Array(flatSurface)};
}
