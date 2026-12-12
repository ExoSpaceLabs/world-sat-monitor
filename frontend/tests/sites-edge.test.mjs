import assert from "node:assert/strict";
import test from "node:test";

test("Sites uses SGP4 for synthetic position and bounded tracks", async () => {
  const {positionAt,sampleTrack,syntheticOmm} = await import("../edge/orbit.ts");
  const now = new Date("2026-10-23T12:00:00.000Z");
  const omm = syntheticOmm(now);
  const p = positionAt(omm,now);
  assert.ok(Number.isFinite(p.lat_deg) && Math.abs(p.lat_deg) <= 90);
  assert.ok(Number.isFinite(p.lon_deg) && Math.abs(p.lon_deg) <= 180);
  assert.ok(p.altitude_km > 100 && p.altitude_km < 3000);
  assert.ok(p.heading_deg >= 0 && p.heading_deg < 360);
  const track = sampleTrack(omm,now,new Date(now.getTime()+240000),60,now);
  assert.equal(track.length,5);
  assert.equal(track[0].segment,"history");
  assert.equal(track[1].segment,"prediction");
  assert.throws(() => sampleTrack(omm,now,new Date(now.getTime()+4*86400000),10,now),
    /per-request sampling limit/);
});

test("Sites returns an explicit configuration error without the D1 binding", async () => {
  const url = new URL("../dist/server/index.js",import.meta.url);
  url.searchParams.set("sites-edge",String(Date.now()));
  const {default:worker} = await import(url.href);
  const res = await worker.fetch(new Request("https://example.test/api/v1/health"),{
    ASSETS:{fetch:async()=>new Response("Not found",{status:404})}
  },{waitUntil(){},passThroughOnException(){}});
  assert.equal(res.status,503);
  assert.match(await res.text(),/Sites D1 binding unavailable/);
});

test("Sites map proxy rejects path traversal and cannot become an open proxy", async () => {
  const url = new URL("../dist/server/index.js",import.meta.url);
  url.searchParams.set("sites-map",String(Date.now()));
  const {default:worker} = await import(url.href);
  const res = await worker.fetch(
    new Request("https://example.test/map/openfreemap/%2F..%2Fsecret"), {},
    {waitUntil(){},passThroughOnException(){}},
  );
  assert.equal(res.status,400);
});

test("Sites initializes real D1, persists settings, and isolates guests", {timeout: 30000}, async () => {
  const {Miniflare} = await import("miniflare");
  const mf = new Miniflare({modules:true, script:"export default {fetch(){return new Response('ok')}}", d1Databases:["DB"]});
  try {
    const db = await mf.getD1Database("DB");
    // Bootstrap a GS-01/02 database before the real worker runs its migration.
    const {schemaSql}=await import("../edge/schema.ts");
    const legacySchema=schemaSql.replace(/^[ \t]*(?:max_range_km|nominal_range_km) INTEGER[^\n]*\n/gm,"");
    await db.batch(legacySchema.split(";").map(s=>s.trim()).filter(Boolean).map(s=>db.prepare(s)));
    const oldVisitor="11111111-2222-4333-8444-555555555555", now=new Date().toISOString();
    await db.prepare("INSERT INTO sites_visitors(id,created_at,last_seen_at,request_day) VALUES(?,?,?,?)").bind(oldVisitor,now,now,now.slice(0,10)).run();
    await db.prepare("INSERT INTO sites_ground_stations(visitor_id,name,latitude_deg,longitude_deg,altitude_m,min_elevation_deg,enabled,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)").bind(oldVisitor,"LEGACY-GS",45,15,12,7.5,0,now,now).run();
    const url = new URL("../dist/server/index.js", import.meta.url);
    url.searchParams.set("sites-d1", String(Date.now()));
    const {default:worker} = await import(url.href);
    const call = (path, cookie = "", method = "GET", body) => worker.fetch(new Request("https://example.test/api/v1/" + path, {
      method, headers:{Cookie:cookie, "Content-Type":"application/json"},
      body:body === undefined ? undefined : JSON.stringify(body),
    }), {DB:db}, {waitUntil(){},passThroughOnException(){}});
    const health = await call("health");
    assert.equal(health.status, 200, await health.clone().text());
    assert.equal((await health.json()).runtime, "sites-d1-sgp4");
    const cookie = health.headers.get("Set-Cookie").split(";")[0];
    const legacy=(await (await call("ground-stations","worldsat_demo="+oldVisitor)).json()).ground_stations;
    assert.equal(legacy.length,1);assert.equal(legacy[0].name,"LEGACY-GS");
    assert.equal(legacy[0].max_range_km,1000);assert.equal(legacy[0].min_elevation_deg,7.5);assert.equal(legacy[0].enabled,false);
    const settings = await (await call("settings", cookie)).json();
    settings.map.qa_marker = "persisted";
    assert.equal((await call("settings", cookie, "PUT", settings)).status, 200);
    assert.equal((await (await call("settings", cookie)).json()).map.qa_marker, "persisted");
    const guest = await call("health");
    const guestCookie = guest.headers.get("Set-Cookie").split(";")[0];
    assert.notEqual(cookie, guestCookie);
    assert.equal((await (await call("settings", guestCookie)).json()).map.qa_marker, undefined);
    assert.equal((await call("satellites/999999999/position", cookie)).status, 200);
    assert.equal((await call("satellites/999999999/track?resolution_seconds=60", cookie)).status, 200);
    assert.equal((await call("satellites", cookie, "POST", null)).status, 422);
    assert.equal((await call("satellites", cookie, "POST", [])).status, 422);
    assert.equal((await call("satellites/999999999/track?start=2026-10-24T00:00:00Z&end=2026-10-23T00:00:00Z", cookie)).status, 422);
    assert.equal((await call("satellites/999999999/track?start=2026-10-23T00:00:00Z&end=2026-10-27T00:00:00Z&resolution_seconds=10", cookie)).status, 422);
    const rejectedReset = await worker.fetch(new Request("https://example.test/api/v1/settings/reset", {
      method:"POST", headers:{Cookie:cookie, Origin:"https://other.example"},
    }), {DB:db}, {waitUntil(){},passThroughOnException(){}});
    assert.equal(rejectedReset.status, 403);
    assert.equal((await (await call("settings", cookie)).json()).map.qa_marker, "persisted");

    const capabilities=await (await call("contacts/capabilities",cookie)).json();
    assert.equal(capabilities.available,false);
    assert.equal((await call("contacts/admission",cookie)).status,501);
    assert.equal((await call("contacts/products",cookie,"POST",{station_ids:[1],runs:[]})).status,501);
    assert.equal((await call("contacts/current",cookie,"POST",{station_ids:[1],satellite_ids:[1],at:new Date().toISOString()})).status,501);
    const gsInput={name:"QA station",latitude_deg:10,longitude_deg:180,altitude_m:0,min_elevation_deg:10,enabled:true};
    const gs=await (await call("ground-stations",cookie,"POST",gsInput)).json();
    assert.equal(gs.longitude_deg,-180);
    assert.equal(gs.max_range_km,null);
    assert.equal(gs.nominal_range_km,undefined);
    assert.equal((await call("ground-stations",cookie,"POST",{...gsInput,max_range_km:0})).status,422);
    assert.equal(gs.visitor_id,undefined);
    assert.equal((await (await call("ground-stations",cookie)).json()).ground_stations.length,1);
    assert.equal((await (await call("ground-stations",guestCookie)).json()).ground_stations.length,0);
    assert.equal((await call("ground-stations/"+gs.id,guestCookie)).status,404);
    assert.equal((await call("ground-stations/"+gs.id,guestCookie,"PUT",gsInput)).status,404);
    assert.equal((await call("ground-stations",cookie,"POST",{...gsInput,latitude_deg:91})).status,422);
    const changed=await (await call("ground-stations/"+gs.id,cookie,"PUT",{...gsInput,enabled:false,max_range_km:2700})).json();
    assert.equal(changed.max_range_km,2700);
    const other=await (await call("ground-stations",cookie,"POST",{...gsInput,name:"Other station",max_range_km:35786})).json();
    assert.equal(other.max_range_km,35786);
    const unlimited=await (await call("ground-stations/"+other.id,cookie,"PUT",{...gsInput,max_range_km:null})).json();
    assert.equal(unlimited.max_range_km,null);
    assert.equal((await (await call("ground-stations/"+gs.id,cookie)).json()).max_range_km,2700);
    assert.equal((await call("ground-stations/"+other.id,cookie,"DELETE")).status,204);
    assert.equal(changed.enabled,false);
    assert.equal((await call("ground-stations/"+gs.id,guestCookie,"DELETE")).status,404);
    assert.equal((await call("ground-stations/"+gs.id,cookie,"DELETE")).status,204);

    // Deterministic cache fixtures: no real provider requests.
    const {syntheticOmm} = await import("../edge/orbit.ts");
    const visitor = cookie.split("=")[1];
    const old = new Date(Date.now()-3*3600000).toISOString();
    const fresh = new Date().toISOString();
    const fixture = id => ({...syntheticOmm(new Date(old)),NORAD_CAT_ID:id,OBJECT_NAME:"QA-"+id});
    const addCache = (key,data,at) => db.prepare("INSERT INTO sites_cache(key,body,fetched_at) VALUES(?,?,?)").bind(key,JSON.stringify(data),at).run();
    const sat = await (await call("satellites",cookie,"POST",{name:"QA-12345",active:true,identifiers:[{namespace:"NORAD_CAT_ID",value:"12345"}]})).json();
    await addCache("gp:12345",[fixture(12345)],old);
    await db.prepare("INSERT INTO sites_provider_retry(key,retry_at) VALUES(?,?)").bind("gp:12345",new Date(Date.now()+60000).toISOString()).run();
    const status = await (await call("satellites/"+sat.id+"/orbital-status",cookie)).json();
    assert.equal(status.element_set.fetched_at,old);
    assert.equal(status.provider.health,"degraded");
    const g = await (await call("groups",cookie,"POST",{name:"QA group",group_type:"custom"})).json();
    await call("groups/"+g.id+"/members",cookie,"POST",{satellite_id:sat.id});
    const s2 = await (await call("satellites",cookie,"POST",{name:"QA-12346",active:true,identifiers:[{namespace:"NORAD_CAT_ID",value:"12346"}]})).json();
    await addCache("gp:12346",[fixture(12346)],fresh);
    await call("groups/"+g.id+"/members",cookie,"POST",{satellite_id:s2.id});
    const groupStatus = await (await call("groups/"+g.id+"/orbital-status",cookie)).json();
    assert.equal(groupStatus.provider_health.degraded,1);
    assert.equal(groupStatus.provider_health.healthy,1);
    const groupPositions = await (await call("groups/"+g.id+"/positions",cookie)).json();
    assert.equal(groupPositions.positions.filter(p=>p.position).length,2);
    // Capacity refusal must leave no partially imported group or satellites.
    const catalog = Array.from({length:200},(_,i)=>fixture(20000+i));
    await addCache("group:stations",catalog,fresh);
    const before = await db.prepare("SELECT count(*) n FROM sites_satellites WHERE visitor_id=?").bind(visitor).first();
    assert.equal((await call("catalog/groups/stations/import",cookie,"POST",{})).status,422);
    const after = await db.prepare("SELECT count(*) n FROM sites_satellites WHERE visitor_id=?").bind(visitor).first();
    assert.equal(after.n,before.n);
    assert.equal((await db.prepare("SELECT count(*) n FROM sites_groups WHERE visitor_id=? AND source_key='stations'").bind(visitor).first()).n,0);
    await addCache("group:weather",[fixture(30001),fixture(30002)],fresh);
    const imported = await call("catalog/groups/weather/import",cookie,"POST",{});
    assert.equal(imported.status,201,await imported.clone().text());
    assert.equal((await imported.json()).group.member_count,2);
  } finally { await mf.dispose(); }
});

// Upgrade the previously released GS-03 schema with explicit finite values.
test("Sites preserves GS-03 range limits and does not backfill unlimited on restart",{timeout:30000},async()=>{
  const {Miniflare}=await import("miniflare");
  const {schemaSql}=await import("../edge/schema.ts");
  const mf=new Miniflare({modules:true,script:"export default {fetch(){return new Response('ok')}}",d1Databases:["DB"]});
  try{
    const db=await mf.getD1Database("DB");
    await db.batch(schemaSql.replace(/^[ \t]*nominal_range_km INTEGER[^\n]*\n/m,"").split(";").map(s=>s.trim()).filter(Boolean).map(s=>db.prepare(s)));
    const visitor="11111111-2222-4333-8444-555555555555", now=new Date().toISOString();
    await db.prepare("INSERT INTO sites_visitors(id,created_at,last_seen_at,request_day) VALUES(?,?,?,?)").bind(visitor,now,now,now.slice(0,10)).run();
    await db.prepare("INSERT INTO sites_ground_stations(visitor_id,name,latitude_deg,longitude_deg,altitude_m,min_elevation_deg,max_range_km,enabled,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)").bind(visitor,"GS-03",0,0,0,10,5000,1,now,now).run();
    const load=async(label)=>{const url=new URL("../dist/server/index.js",import.meta.url);url.searchParams.set("range-migration",label);return (await import(url.href)).default;};
    const request=(worker,path,method="GET",body)=>worker.fetch(new Request("https://example.test/api/v1/"+path,{method,headers:{Cookie:"worldsat_demo="+visitor,"Content-Type":"application/json"},body:body===undefined?undefined:JSON.stringify(body)}),{DB:db},{waitUntil(){},passThroughOnException(){}});
    let worker=await load("first");
    let r=await request(worker,"ground-stations");assert.equal(r.status,200,await r.clone().text());
    const station=(await r.json()).ground_stations[0];assert.equal(station.max_range_km,5000);
    r=await request(worker,"ground-stations/"+station.id,"PUT",{name:station.name,latitude_deg:0,longitude_deg:0,altitude_m:0,min_elevation_deg:10,max_range_km:null,enabled:true});
    assert.equal(r.status,200,await r.clone().text());assert.equal((await r.json()).max_range_km,null);
    worker=await load("restart");r=await request(worker,"ground-stations/"+station.id);assert.equal(r.status,200,await r.clone().text());assert.equal((await r.json()).max_range_km,null);
  }finally{await mf.dispose();}
});
