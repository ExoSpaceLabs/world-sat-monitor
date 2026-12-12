/** Shared production GLSL; also exercised by the browser pixel regression. */
export const CONTACT_VERTEX_BODY=`in vec3 a_vertex;
in float a_mock;
uniform highp mat4 u_contact_globe_matrix;
uniform highp float u_earth_radius_m;
uniform highp float u_globe;
out highp vec3 v_world;
out float v_mock;
void main(){
  v_world=vec3(0.0);
  v_mock=a_mock;
#ifdef GLOBE
  if(u_globe>0.5){
    v_world=projectToSphere(a_vertex.xy)*(1.0+a_vertex.z/u_earth_radius_m);
    // Match the actual orbital marker's camera projection, including x/y/w.
    // The map's finite far plane is sized for terrain, not orbital distances.
    // Earth visibility is handled per fragment instead of using that depth.
    gl_Position=u_contact_globe_matrix*vec4(v_world,1.0);
    gl_Position.z = 0.0;
    return;
  }
#endif
  gl_Position=projectTileFor3D(a_vertex.xy,a_vertex.z);
}`;

export const CONTACT_FRAGMENT_SOURCE=`#version 300 es
precision highp float;
in highp vec3 v_world;
in float v_mock;
uniform vec3 u_camera;
uniform float u_globe;
uniform float u_street;
uniform float u_surface;
out vec4 fragColor;
void main(){
  vec3 color=v_mock>0.5?vec3(0.98,0.70,0.26):vec3(0.32,0.86,0.57);
  bool overEarth=u_globe<0.5;
  if(u_globe>0.5&&u_surface>0.5){
    // Surface arcs are tessellated chords. Normalize interpolated points
    // before limb testing so microscopic chord sag does not hide them.
    if(dot(normalize(v_world),u_camera)<=1.0)discard;
    overEarth=true;
  }else if(u_globe>0.5){
    vec3 ray=v_world-u_camera;
    float a=dot(ray,ray);
    if(a>0.0){
      float t=-dot(u_camera,ray)/a;
      vec3 closest=u_camera+t*ray;
      float radiusSquared=dot(closest,closest);
      // The finite camera-to-fragment segment, not the satellite's nadir
      // hemisphere and not the infinite camera ray, determines occlusion.
      // Tolerance protects the surface anchor from floating-point tangency.
      if(t>0.0&&t<1.0&&radiusSquared<1.0-1e-6) discard;
      // For Street contrast the infinite forward ray is intentional.
      overEarth=t>0.0&&radiusSquared<=1.0;
    }
  }
  if(u_street>0.5&&overEarth)color=vec3(0.025,0.035,0.039);
  fragColor=vec4(color,0.95);
}`;
