"use client";
import {useEffect,useMemo,useRef,useState} from "react";
import type {CustomLayerInterface,CustomRenderMethodInput,Map as MapLibreMap} from "maplibre-gl";
import type {GroundStation} from "../../domain/ground-station";
import {buildConeGeometry,selectConeStations} from "../../domain/ground-station-cone";
import type {MapSession} from "../../domain/types";
import {usesStreetContrast} from "../../maps/theme";
import {EARTH_RADIUS_KM} from "../../domain/satellite";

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
in float a_fraction;
out highp float v_fraction;
out highp vec3 v_world;
void main(){
  v_fraction=a_fraction;
#ifdef GLOBE
  v_world=projectToSphere(a_vertex.xy)*(1.0+a_vertex.z/${(EARTH_RADIUS_KM*1000).toFixed(1)});
#else
  v_world=vec3(0.0);
#endif
  gl_Position=projectTileFor3D(a_vertex.xy,a_vertex.z);
}`);
  let fs:WebGLShader|null=null, p:WebGLProgram|null=null;
  try{
    fs=compile(gl,gl.FRAGMENT_SHADER,`#version 300 es
precision highp float;
in highp float v_fraction;
in highp vec3 v_world;
uniform vec3 u_camera;
uniform float u_street;
uniform float u_globe;
uniform float u_outline;
uniform float u_opacity;
out vec4 fragColor;
void main(){
  vec3 color=vec3(0.25,0.83,0.97);
  if(u_street>0.5){
    vec3 ray=v_world-u_camera;
    float a=dot(ray,ray), b=2.0*dot(u_camera,ray), c=dot(u_camera,u_camera)-1.0;
    float d=b*b-4.0*a*c;
    // Equivalent to farRoot > 0, without a per-fragment square root.
    bool overEarth=u_globe<0.5 || (a>0.0 && d>=0.0 && (b<0.0 || c<0.0));
    if(overEarth)color=vec3(0.025,0.035,0.039);
  }
  float remaining=clamp(1.0-abs(v_fraction),0.0,1.0);
  float alpha=mix(0.025,0.24,pow(remaining,1.4));
  if(v_fraction<0.0)alpha*=remaining;
  if(u_outline>0.5)alpha=0.56*(v_fraction<0.0?remaining:1.0);
  fragColor=vec4(color,alpha*u_opacity);
}`);
    p=gl.createProgram();if(!p)throw Error("Cannot allocate cone program");
    gl.attachShader(p,vs);gl.attachShader(p,fs);gl.linkProgram(p);
    if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(p)??"Cone program failed");
    const uniforms=new Map<string,WebGLUniformLocation|null>();
    for(const name of ["u_projection_matrix","u_projection_fallback_matrix","u_projection_tile_mercator_coords","u_projection_clipping_plane","u_projection_transition","u_camera","u_globe","u_street","u_outline","u_opacity"])uniforms.set(name,gl.getUniformLocation(p,name));
    const result={p,vertex:gl.getAttribLocation(p,"a_vertex"),fraction:gl.getAttribLocation(p,"a_fraction"),u:(name:string)=>uniforms.get(name)??null};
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
  private globeSurface:WebGLBuffer|null=null;
  private flatSurface:WebGLBuffer|null=null;
  private programs=new Map<string,ReturnType<typeof program>>();
  private dirty=true;
  private failed=false;
  private signature="";
  constructor(private geometry:Geometry,private report:(status:Report)=>void,private opacity:number){}
  private status(next:Report){const signature=JSON.stringify(next);if(signature!==this.signature){this.signature=signature;this.report(next);}}
  setOpacity(opacity:number){this.opacity=opacity;this.map?.triggerRepaint();}
  update(geometry:Geometry){this.geometry=geometry;this.dirty=true;this.map?.triggerRepaint();}
  onAdd(map:MapLibreMap,gl:WebGL2RenderingContext){
    this.map=map;this.vao=gl.createVertexArray();this.globe=gl.createBuffer();this.flat=gl.createBuffer();
    this.globeSurface=gl.createBuffer();this.flatSurface=gl.createBuffer();
    if(!this.vao||!this.globe||!this.flat||!this.globeSurface||!this.flatSurface){this.onRemove(map,gl);throw Error("Cannot allocate cone buffers");}
    map.triggerRepaint();
  }
  render(gl:WebGL2RenderingContext,args:CustomRenderMethodInput){
    if(this.failed||gl.isContextLost()||!this.map||!this.vao||!this.globe||!this.flat||!this.globeSurface||!this.flatSurface)return;
    const previous=capture(gl);
    try{
      const key=args.shaderData.variantName;
      let shader=this.programs.get(key);
      if(!shader){shader=program(gl,args.shaderData);this.programs.set(key,shader);}
      gl.bindVertexArray(this.vao);
      if(this.dirty){
        gl.bindBuffer(gl.ARRAY_BUFFER,this.globe);gl.bufferData(gl.ARRAY_BUFFER,this.geometry.globe,gl.STATIC_DRAW);
        gl.bindBuffer(gl.ARRAY_BUFFER,this.flat);gl.bufferData(gl.ARRAY_BUFFER,this.geometry.flat,gl.STATIC_DRAW);
        gl.bindBuffer(gl.ARRAY_BUFFER,this.globeSurface);gl.bufferData(gl.ARRAY_BUFFER,this.geometry.globeSurface,gl.STATIC_DRAW);
        gl.bindBuffer(gl.ARRAY_BUFFER,this.flatSurface);gl.bufferData(gl.ARRAY_BUFFER,this.geometry.flatSurface,gl.STATIC_DRAW);
        this.dirty=false;
      }
      const globe=Boolean(this.map._camera.transform.getClippingPlane());
      const vertices=(globe?this.geometry.globe:this.geometry.flat).length/4;
      const surfaceVertices=(globe?this.geometry.globeSurface:this.geometry.flatSurface).length/4;
      gl.enableVertexAttribArray(shader.vertex);
      gl.useProgram(shader.p);
      const p=args.getProjectionData({tileID:{wrap:0,canonical:{x:0,y:0,z:0}},applyGlobeMatrix:true});
      gl.uniformMatrix4fv(shader.u("u_projection_matrix"),false,p.mainMatrix);
      gl.uniformMatrix4fv(shader.u("u_projection_fallback_matrix"),false,p.fallbackMatrix);
      gl.uniform4f(shader.u("u_projection_tile_mercator_coords"),...p.tileMercatorCoords);
      gl.uniform4f(shader.u("u_projection_clipping_plane"),...p.clippingPlane);
      gl.uniform1f(shader.u("u_projection_transition"),p.projectionTransition);
      const camera=this.map._camera.transform.cameraPosition;
      gl.uniform3f(shader.u("u_camera"),camera[0],camera[1],camera[2]);
      gl.uniform1f(shader.u("u_globe"),globe?1:0);
      gl.uniform1f(shader.u("u_street"),usesStreetContrast(this.map)?1:0);
      // Read the shared Earth depth buffer, but never write translucent lines into it.
      gl.depthMask(false);gl.disable(gl.STENCIL_TEST);gl.disable(gl.CULL_FACE);
      // Straight-alpha RGB, source-over framebuffer alpha. Using SRC_ALPHA for
      // alpha too squares the source alpha and punches holes in opaque Earth.
      gl.enable(gl.BLEND);gl.blendEquation(gl.FUNC_ADD);
      gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
      gl.uniform1f(shader.u("u_opacity"),this.opacity);
      gl.uniform1f(shader.u("u_outline"),0);
      gl.bindBuffer(gl.ARRAY_BUFFER,globe?this.globeSurface:this.flatSurface);
      gl.vertexAttribPointer(shader.vertex,3,gl.FLOAT,false,16,0);
      gl.enableVertexAttribArray(shader.fraction);gl.vertexAttribPointer(shader.fraction,1,gl.FLOAT,false,16,12);
      gl.drawArrays(gl.TRIANGLES,0,surfaceVertices);
      gl.uniform1f(shader.u("u_outline"),1);
      gl.bindBuffer(gl.ARRAY_BUFFER,globe?this.globe:this.flat);
      gl.vertexAttribPointer(shader.vertex,3,gl.FLOAT,false,16,0);
      gl.vertexAttribPointer(shader.fraction,1,gl.FLOAT,false,16,12);
      gl.drawArrays(gl.LINES,0,vertices);
      this.status({ready:true,vertices:vertices+surfaceVertices,error:null});
    }catch(e){this.failed=true;this.status({ready:false,vertices:0,error:e instanceof Error?e.message:String(e)});}

    finally{restore(gl,previous);}
  }
  onRemove(_map:MapLibreMap,gl:WebGL2RenderingContext){
    if(this.vao)gl.deleteVertexArray(this.vao);if(this.globe)gl.deleteBuffer(this.globe);if(this.flat)gl.deleteBuffer(this.flat);
    if(this.globeSurface)gl.deleteBuffer(this.globeSurface);if(this.flatSurface)gl.deleteBuffer(this.flatSurface);
    for(const s of this.programs.values())gl.deleteProgram(s.p);
    this.programs.clear();this.vao=null;this.globe=null;this.flat=null;this.globeSurface=null;this.flatSurface=null;this.map=null;
  }
}
type Props={mapSession:MapSession|null;stations:GroundStation[];visible:boolean;hiddenIds:number[];opacity:number;displayKm:number};
export function GroundStationConeLayer({mapSession,stations,visible,hiddenIds,opacity,displayKm}:Props){
  const [status,setStatus]=useState<Report>(EMPTY);
  const ref=useRef<ConeLayer|null>(null);
  const geometry=useMemo(()=>visible&&mapSession?buildConeGeometry(selectConeStations(stations,hiddenIds).stations,mapSession.maplibre.EXTENT,displayKm):null,[visible,mapSession,stations,hiddenIds,displayKm]);
  const geometryRef=useRef(geometry);
  const opacityRef=useRef(opacity);
  useEffect(()=>{opacityRef.current=opacity;ref.current?.setOpacity(opacity);},[opacity]);
  useEffect(()=>{geometryRef.current=geometry;if(geometry)ref.current?.update(geometry);},[geometry]);
  useEffect(()=>{
    if(!visible||!mapSession||!geometryRef.current)return;
    const map=mapSession.map;
    let active=true;
    const layer=new ConeLayer(geometryRef.current,s=>{if(active)setStatus(s);},opacityRef.current);
    ref.current=layer;
    try{if(map.getLayer(layer.id))map.removeLayer(layer.id);map.addLayer(layer);}
    catch(e){const error=e instanceof Error?e.message:String(e);queueMicrotask(()=>{if(active)setStatus({ready:false,vertices:0,error});});}
    return()=>{active=false;if(ref.current===layer){if(map.getLayer(layer.id))map.removeLayer(layer.id);ref.current=null;}};
  },[visible,mapSession]);
  return <span hidden={!visible||!status.error} className="gs-cone-status" role={visible&&status.error?"alert":undefined} data-layer="ground-station-cones" data-ready={visible&&status.ready?"true":"false"} data-vertices={visible?status.vertices:0}>{visible&&status.error?"Visibility cone rendering failed: "+status.error:null}</span>;
}
