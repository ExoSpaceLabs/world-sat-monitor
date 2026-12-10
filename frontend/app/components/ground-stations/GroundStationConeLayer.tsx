"use client";
import {useEffect,useMemo,useRef,useState} from "react";
import type {CustomLayerInterface,CustomRenderMethodInput,Map as MapLibreMap} from "maplibre-gl";
import type {GroundStation} from "../../domain/ground-station";
import {buildConeGeometry,selectConeStations} from "../../domain/ground-station-cone";
import type {MapSession} from "../../domain/types";

export const GROUND_STATION_CONE_LAYER_ID="ground-station-visibility-cones";
type Geometry=ReturnType<typeof buildConeGeometry>;
type Report={ready:boolean;vertices:number;error:string|null};
const EMPTY:Report={ready:false,vertices:0,error:null};
function compile(gl:WebGL2RenderingContext,type:number,source:string){
  const shader=gl.createShader(type);
  if(!shader)throw Error("Cannot allocate cone shader");
  gl.shaderSource(shader,source);gl.compileShader(shader);
  if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS)){
    const msg=gl.getShaderInfoLog(shader);gl.deleteShader(shader);throw Error(msg??"Cone shader failed");
  }
  return shader;
}
function program(gl:WebGL2RenderingContext,data:CustomRenderMethodInput["shaderData"]){
  const vs=compile(gl,gl.VERTEX_SHADER,`#version 300 es
${data.vertexShaderPrelude}
${data.define}
in vec3 a_vertex;
void main(){gl_Position=projectTileFor3D(a_vertex.xy,a_vertex.z);}`);
  let fs:WebGLShader|null=null, p:WebGLProgram|null=null;
  try{
    fs=compile(gl,gl.FRAGMENT_SHADER,`#version 300 es
precision highp float;
uniform vec4 u_color;
out vec4 fragColor;
void main(){fragColor=u_color;}`);
    p=gl.createProgram();if(!p)throw Error("Cannot allocate cone program");
    gl.attachShader(p,vs);gl.attachShader(p,fs);gl.linkProgram(p);
    if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(p)??"Cone program failed");
    const result={p,vertex:gl.getAttribLocation(p,"a_vertex"),u:(name:string)=>gl.getUniformLocation(p!,name)};
    return result;
  }catch(e){if(p)gl.deleteProgram(p);throw e;}finally{gl.deleteShader(vs);if(fs)gl.deleteShader(fs);}
}
function capture(gl:WebGL2RenderingContext){
  return {vao:gl.getParameter(gl.VERTEX_ARRAY_BINDING) as WebGLVertexArrayObject|null,
    buffer:gl.getParameter(gl.ARRAY_BUFFER_BINDING) as WebGLBuffer|null,
    program:gl.getParameter(gl.CURRENT_PROGRAM) as WebGLProgram|null,
    mask:gl.getParameter(gl.DEPTH_WRITEMASK) as boolean,
    srcRgb:gl.getParameter(gl.BLEND_SRC_RGB) as number,dstRgb:gl.getParameter(gl.BLEND_DST_RGB) as number,
    srcAlpha:gl.getParameter(gl.BLEND_SRC_ALPHA) as number,dstAlpha:gl.getParameter(gl.BLEND_DST_ALPHA) as number,
    eqRgb:gl.getParameter(gl.BLEND_EQUATION_RGB) as number,eqAlpha:gl.getParameter(gl.BLEND_EQUATION_ALPHA) as number,
    blend:gl.isEnabled(gl.BLEND),stencil:gl.isEnabled(gl.STENCIL_TEST),cull:gl.isEnabled(gl.CULL_FACE),
    depth:gl.isEnabled(gl.DEPTH_TEST)};
}
function restore(gl:WebGL2RenderingContext,s:ReturnType<typeof capture>){
  gl.bindVertexArray(s.vao);gl.bindBuffer(gl.ARRAY_BUFFER,s.buffer);gl.useProgram(s.program);
  gl.depthMask(s.mask);gl.blendFuncSeparate(s.srcRgb,s.dstRgb,s.srcAlpha,s.dstAlpha);
  gl.blendEquationSeparate(s.eqRgb,s.eqAlpha);
  for(const [cap,enabled] of [[gl.BLEND,s.blend],[gl.STENCIL_TEST,s.stencil],[gl.CULL_FACE,s.cull],[gl.DEPTH_TEST,s.depth]] as const){
    if(enabled)gl.enable(cap);else gl.disable(cap);
  }
}
class ConeLayer implements CustomLayerInterface{
  readonly id=GROUND_STATION_CONE_LAYER_ID;
  readonly type="custom" as const;
  readonly renderingMode="3d" as const;
  private map:MapLibreMap|null=null;
  private vao:WebGLVertexArrayObject|null=null;
  private globe:WebGLBuffer|null=null;
  private flat:WebGLBuffer|null=null;
  private programs=new Map<string,ReturnType<typeof program>>();
  private dirty=true;
  private signature="";
  constructor(private geometry:Geometry,private report:(status:Report)=>void){}
  private status(next:Report){const signature=JSON.stringify(next);if(signature!==this.signature){this.signature=signature;this.report(next);}}
  update(geometry:Geometry){this.geometry=geometry;this.dirty=true;this.map?.triggerRepaint();}
  onAdd(map:MapLibreMap,gl:WebGL2RenderingContext){
    this.map=map;this.vao=gl.createVertexArray();this.globe=gl.createBuffer();this.flat=gl.createBuffer();
    if(!this.vao||!this.globe||!this.flat){this.onRemove(map,gl);throw Error("Cannot allocate cone buffers");}
    map.triggerRepaint();
  }
  render(gl:WebGL2RenderingContext,args:CustomRenderMethodInput){
    if(!this.map||!this.vao||!this.globe||!this.flat)return;
    const previous=capture(gl);
    try{
      const key=args.shaderData.variantName;
      let shader=this.programs.get(key);
      if(!shader){shader=program(gl,args.shaderData);this.programs.set(key,shader);}
      gl.bindVertexArray(this.vao);
      if(this.dirty){
        gl.bindBuffer(gl.ARRAY_BUFFER,this.globe);gl.bufferData(gl.ARRAY_BUFFER,this.geometry.globe,gl.STATIC_DRAW);
        gl.bindBuffer(gl.ARRAY_BUFFER,this.flat);gl.bufferData(gl.ARRAY_BUFFER,this.geometry.flat,gl.STATIC_DRAW);
        this.dirty=false;
      }
      const globe=Boolean(this.map._camera.transform.getClippingPlane());
      const vertices=(globe?this.geometry.globe:this.geometry.flat).length/3;
      gl.bindBuffer(gl.ARRAY_BUFFER,globe?this.globe:this.flat);
      gl.enableVertexAttribArray(shader.vertex);gl.vertexAttribPointer(shader.vertex,3,gl.FLOAT,false,0,0);
      gl.useProgram(shader.p);
      const p=args.getProjectionData({tileID:{wrap:0,canonical:{x:0,y:0,z:0}},applyGlobeMatrix:true});
      gl.uniformMatrix4fv(shader.u("u_projection_matrix"),false,p.mainMatrix);
      gl.uniformMatrix4fv(shader.u("u_projection_fallback_matrix"),false,p.fallbackMatrix);
      gl.uniform4f(shader.u("u_projection_tile_mercator_coords"),...p.tileMercatorCoords);
      gl.uniform4f(shader.u("u_projection_clipping_plane"),...p.clippingPlane);
      gl.uniform1f(shader.u("u_projection_transition"),p.projectionTransition);
      gl.uniform4f(shader.u("u_color"),0.25,0.83,0.97,0.72);
      // Read the shared Earth depth buffer, but never write translucent lines into it.
      gl.depthMask(false);gl.disable(gl.STENCIL_TEST);gl.disable(gl.CULL_FACE);
      gl.enable(gl.BLEND);gl.blendEquation(gl.FUNC_ADD);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
      gl.drawArrays(gl.LINES,0,vertices);
      this.status({ready:true,vertices,error:null});
    }catch(e){this.status({ready:false,vertices:0,error:e instanceof Error?e.message:String(e)});}
    finally{restore(gl,previous);}
  }
  onRemove(_map:MapLibreMap,gl:WebGL2RenderingContext){
    if(this.vao)gl.deleteVertexArray(this.vao);if(this.globe)gl.deleteBuffer(this.globe);if(this.flat)gl.deleteBuffer(this.flat);
    for(const s of this.programs.values())gl.deleteProgram(s.p);
    this.programs.clear();this.vao=null;this.globe=null;this.flat=null;this.map=null;
  }
}
type Props={mapSession:MapSession|null;stations:GroundStation[];visible:boolean;rangeKm:number;stationId:number|null};
export function GroundStationConeLayer({mapSession,stations,visible,rangeKm,stationId}:Props){
  const [status,setStatus]=useState<Report>(EMPTY);
  const ref=useRef<ConeLayer|null>(null);
  const geometry=useMemo(()=>visible&&mapSession?buildConeGeometry(selectConeStations(stations,stationId).stations,rangeKm,mapSession.maplibre.EXTENT):null,[visible,mapSession,stations,rangeKm,stationId]);
  const geometryRef=useRef(geometry);
  useEffect(()=>{geometryRef.current=geometry;if(geometry)ref.current?.update(geometry);},[geometry]);
  useEffect(()=>{
    if(!visible||!mapSession||!geometryRef.current)return;
    const map=mapSession.map;
    let active=true;
    const layer=new ConeLayer(geometryRef.current,s=>{if(active)setStatus(s);});
    ref.current=layer;
    try{if(map.getLayer(layer.id))map.removeLayer(layer.id);map.addLayer(layer);}
    catch(e){const error=e instanceof Error?e.message:String(e);queueMicrotask(()=>{if(active)setStatus({ready:false,vertices:0,error});});}
    return()=>{active=false;if(map.getLayer(layer.id))map.removeLayer(layer.id);if(ref.current===layer)ref.current=null;};
  },[visible,mapSession]);
  return <span hidden={!visible||!status.error} className="gs-cone-status" role={visible&&status.error?"alert":undefined} data-layer="ground-station-cones" data-ready={visible&&status.ready?"true":"false"} data-vertices={visible?status.vertices:0}>{visible&&status.error?"Visibility cone rendering failed: "+status.error:null}</span>;
}
