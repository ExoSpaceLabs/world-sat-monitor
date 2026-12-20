# Ground stations (v1.3 development)

GS-01/02 (#46): separate registry and independently togglable surface markers for
Single and Group display. The dedicated topbar panel owns CRUD, station enable
state, marker and label preferences. Preferences persist via existing application
settings; station records persist in PostgreSQL (Compose) or guest-scoped D1
(Sites; 200-station cap). No default fictitious ground stations are inserted.

API: GET/POST /api/v1/ground-stations; GET/PUT/DELETE /api/v1/ground-stations/{id}.
POST/PUT accept name, latitude_deg [-90,90], longitude_deg [-180,180] (180
canonicalized to -180), altitude_m [-1000,100000] WGS84 ellipsoid height,
min_elevation_deg [0,90] (default 10) and enabled (default true).
PUT replaces the entire record. IDs stable; deletion explicit. No communication
claim is made. Markers are cyan diamonds on the map surface, not altitude
markers; disabled stations are retained but hidden. Station names and marker
visibility are independent persisted display preferences (markers off by default).

GS-03 (#52): visibility cones (geometric minimum-elevation mask, not RF beam).
GS-04 (#53): backend-calculated geometric visibility and contact lines.
GS-05 (#47): predicted pass windows and reusable contact analysis data.
GS-06 (#48): networks/contact planning. #50: analysis dashboard.

Testing: backend validation, additive migrations, D1 guest isolation/CRUD, real
browser management and marker toggles, settings persistence and mobile controls.
Native GPU verification of occlusion, polar/dateline rendering and live basemaps
is still required before release; the browser test does not qualify every pixel.

Station activation is an explicit per-row ENABLE/DISABLE action, persisted immediately
on successful API response; editing coordinates or elevation is separate. The creation
form can create a disabled station. Global marker visibility never modifies station
activation. Activation errors leave the last confirmed state visible.

GS-03 implementation: WGS84 geodetic station converted to ECEF, local ENU
unit rays at the configured elevation mask, and ECEF points converted back to
geodetic positions for MapLibre's spherical 3D rendering. The cyan wireframe
uses 48 ring edges and 12 sampled rays; 90° degenerates to the zenith ray.
Range is slant ray length (100–5000 km; default 1000 km), not a physical
communication limit. Negative ellipsoid heights are clamped to the visual map
surface; the geometry model retains the actual station height. Cone visibility
and range persist; scope is all enabled (max 64, explicit count) or one selected
station (session-only). Marker visibility and activation are independent.
Flat Mercator clips at its representable latitude and splits the antimeridian;
globe rendering uses depth occlusion and supports polar geometry. No RF, contact
or pass calculations are added by this rendering stage.

Both cone ray range and minimum elevation use sliders. Range is a global display
preference (100 km increments); station elevation is a per-station operational
mask (0–90 degrees, 0.1 degree UI increments). Editing an existing station previews
its cone when enabled and within scope, without mutating stored station data until
SAVE STATION. Cancel or close discards the preview. Creation uses the same slider.

Rendering revision after native review: the visibility region is a spherical
sector (slant range centred on the station), comprising tessellated elevation-mask
side and spherical outer cap. Surface opacity fades with normalized slant range;
only the rim boundary remains outlined, except a zenith ray at 90 degrees.
Street basemap uses the same camera-ray/Earth overlap contrast convention as
orbital tracks: black over the Earth disk and cyan in space, including in the
fragment shader. Flat Mercator clips triangles at the world edges. This is a
translucent boundary mesh, not volumetric ray marching or an RF link budget.
Per-station range and consolidated navigation are tracked separately in #56/#57.

GS-03B: max_range_km is now a station-owned nominal slant limit (integer 100–5000 km; default 1000 km for legacy and new records). The previous display-only global range is discarded, not converted into physical capability. PostgreSQL and D1 apply additive migrations without deleting stations. Both range and elevation preview while editing and persist only on Save. Global volume opacity and per-ID hidden-volume preferences persist separately from activation. A future link budget must qualify the nominal range; this is not measured RF capability.

GS-03C: navigation now has one Settings button (Map / Orbital / Ground Stations) and Manager (Single / Grouped / Ground Stations). Manager owns station definition, operational activation and CRUD; editor above a separately scrollable registry. Settings owns rendering only, with independent category resets; resetting Map does not reset station rendering or physical data. The existing Single/Group orbital settings continue to follow the selected display mode. Ground station slider previews are cancelled when leaving the Manager tab or closing it.

Migration regression coverage: old PostgreSQL and D1 station rows retain identity,
activation and elevation with new nominal range default, and repeated migration
must not reset a configured range. Settings tests cover old display-range removal,
per-station volume choices, opacity and independent Map reset.

Ground-station display note (superseded by GS-04 visibility hierarchy below):
hiding station markers now suppresses all dependent display layers.

Optional range (#59): station max_range_km is null (no configured nominal
slant-range restriction) or a positive integer in km, bounded only by JSON safe
integer representation. New stations default to null. Existing explicit finite
values are retained; legacy GS-01/02 records retain the previous 1000 km migration
default. The Manager offers Unlimited/Custom plus slider and numeric input.
Rendering extent is a separate Settings preference (500–10000 km, default 5000).
A sector closes only when its configured range is within that extent. Otherwise
only the elevation boundary surface is drawn, fading to zero with no terminal cap
or rim. The 90 degree mask is a fading zenith ray. D1 retains the old range column
internally and atomically copies it to a new nullable nominal_range_km column;
the public API continues to use max_range_km. No RF availability is implied.

Native Street freeze reported during optional-range acceptance (13/15 checks
passed, Street and subsequent reset not accepted). Recovery: close affected
browser tab, GET /api/v1/settings, preserve the payload and PUT it back with
map.basemap="dark" and map.ground_station_cones_visible=false. Never remove
Compose volumes to recover display settings. Basemap style replacement now
invalidates custom-layer sessions, uses a complete style replacement rather
than style diff, pauses camera rotation while transitioning, and reconciles
settings loaded during initial map construction. Cone shader avoids repeated
uniform lookups and repeated render exceptions. Browser regression combines
closed, long-range and unlimited sectors on Street, reload and reset. Exact
native cause remains unconfirmed; fixture tiles/software WebGL are not native
GPU or live tile-provider qualification.

Native follow-up: Street contrast and station reset passed; reload displayed
Themed while the Settings selection remained Street. Map construction now
waits for the initial settings request (including failure/default handling).
The globe host exposes the installed basemap derived from actual map sources.
The mixed-sector regression delays settings hydration, verifies persisted
Street/volume preferences, requires a Street tile response after reload, and
checks the installed source and restored cone readiness before switching back.

SSR compatibility correction: retain the GlobeMap shell in initial HTML;
wait for settingsReady inside the MapLibre construction effect instead of
conditionally mounting the entire component. Synchronize desired preferences
before initialization. The existing SSR regression remains intact and now
checks the loading-state host without a prematurely created WebGL canvas.

GS-04 display eligibility (user decision): enabled in Manager AND globally
shown AND individually shown in Settings. Per-station marker hide preferences
persist independently of per-station volume choices; hide/show does not modify
activation or physical parameters. Global or individual hiding suppresses
marker, name, cone and future live contact processing/rendering. Cones and live
contact lines are independently toggled; cone toggle, hidden cone IDs, rendering
extent and opacity must never affect contact eligibility. The live contact client
must send only committed eligible station IDs, stop requests and discard stale
responses when scope changes; backend additionally rejects/skips disabled
stations before numerical evaluation. Camera occlusion is not a visibility
preference. Future explicit analysis requests are separate from live rendering
scope and may choose enabled stations regardless of their map display setting.

### GS-04B contact snapshot contract (Compose)

GET /api/v1/contacts/capabilities reports availability and request limits.
POST /api/v1/contacts/current accepts explicit station_ids, satellite_ids and
at (timezone-aware simulation UTC). Limits: 200 stations, 512 satellites,
4096 pairs per request, timestamp within 15 days of current UTC. Duplicate IDs
are deduplicated; over-budget requests rejected, never silently truncated.
Only enabled requested stations are evaluated. Missing and disabled IDs are
reported; if all requested stations are excluded, no orbital query is performed.
Satellite selection does not enforce active status (group members can be displayed
without individual activation). Clients must supply only shown station IDs for
live visualization. Map visibility is not stored in physical station records.

A single bounded query reads the latest completed covering run and ECEF sample
brackets, in a repeatable-read read-only transaction. Uses the same interpolation
as position endpoints; no upstream fetch or SGP4 execution in the request.
No extrapolation; reject gaps above the stored run's expected tier-specific cadence + 1 s.
Element freshness uses existing provider policy at max(request time, wall UTC);
stale/unknown non-mock sources fail closed. Synthetic fixtures remain explicitly
marked. Each satellite carries state time, ECEF, run/element IDs, epoch, age,
freshness and bracket timestamps. Range rate is approximate linear ECEF sample
slope, null at a single exact sample. Each pair reports geometry, visibility
and rejection reason; no actual RF claim. Sites capability explicitly unavailable
until a separately qualified adapter is implemented. No fake contact lines.

GS-04C initial live client: independent persistent Contact lines toggle (off
by default). Requests only enabled/shown committed stations and the actual
Single/Group position frame. The response is accepted only for matching
station scope, position time and propagation run ID; old responses are
aborted and discarded. No contact polling while the parent station layer or
contact toggle is off. Sites capability failure is shown explicitly. A dedicated
3D line layer reads Earth depth and uses true orbital altitude (including when
group markers are in Nadir mode); it does not depend on cone geometry, opacity,
or rendering distance. Green geometric lines, amber for synthetic fixtures,
black over the Earth disk on Street. The visual endpoint uses the surface marker
on the spherical map and actual ECEF satellite radius; WGS84 eligibility remains
server-side. Contact results are snapshot-based, not continuous RF availability.

Live contact client coalesces frames with at most one in-flight request per
stable selection and a 250 ms minimum interval. Results for outdated frames
are not rendered (including at accelerated time or slow API responses); this
can transiently suppress lines instead of displaying incorrect positions.
The dedicated layer remains installed while the eligible scope is active, with
empty buffers when no qualified contacts are available, avoiding per-frame
WebGL resource churn. Automated tests cover scope exclusion, run/time matching,
true altitude and flat-world clipping, actual Compose snapshot integration and
live cone-independent request suppression. Native browser qualification pending.

Group regression also verifies that switching into a real fixture group and
changing its marker placement to Nadir retains the contact line at orbital
altitude, using geometry-derived maximum altitude diagnostics. Single/Group
selection clears obsolete contact frames before the next position update.

### GS-04D: precomputed contact products (#62, architecture correction)

Native acceptance of the snapshot implementation: 18/19 PASS; Group/Nadir
native test unavailable with current satellites (automated test passed in CI
#524). The live line briefly disappears while the next snapshot is calculated.
This is not the final architecture. The live renderer will consume persisted
backend contact products rather than request numerical evaluation for each
position update. PR #58 stays draft until the replacement is qualified.

Products are keyed by propagation run, station ID, physical geometry hash and
algorithm/policy version. Store compact half-open UTC coverage and visibility
intervals, with explicit readiness/provenance; empty visibility with known
coverage is not equivalent to unavailable data. The initial interval kernel
partitions each valid ECEF linear interpolation segment at analytic candidate
boundaries and classifies intervals using the existing WGS84 point kernel.
This handles interior-only short windows without requiring a positive stored
sample. It is not independent SGP4 boundary refinement or RF qualification.
Future #47 must address propagation/interpolation accuracy and pass metrics.

Planned backend stage reconciles completed propagation runs with enabled and
shown stations and uses bounded durable work. Physical station changes and new
runs invalidate affected keys; display-only changes do not. Hiding/disabling
stations suppresses new live jobs and lines. Re-show can reuse valid products or
backfill missing ones. Contact-line toggle remains independent of cone controls;
proposed eager products for enabled/shown stations allow instant line toggling.
Retain valid matching generations across refreshes; never apply stale or mismatched
geometry/run data. New products awaiting computation must be explicitly pending.
Subsequent API and client increments must remove frame-triggered evaluation.
This commit adds only the pure interval kernel and tests, not the persistence,
worker, read API or replacement renderer. Existing snapshot path remains active.

#### GS-04D persistence and worker

PostgreSQL contact_products uses (run_id, station_id, geometry_key,
algorithm_version) as its immutable product identity. Coverage and windows are
compact JSON UTC interval arrays; a ready empty window list is valid. Missing
row = pending; running/error/ready persisted, with attempts and retry_at.
Foreign keys cascade station/run deletion. Superseded, obsolete-geometry or
unmonitored products are pruned in bounded batches after retention (24h default).
Physical geometry is fingerprinted without station name, activation or display
preferences. The current monitored run is selected from satellite_current_state;
active satellites and leased displayed group members are eligible. Older runs
are not proactively backfilled. Protect leased groups in trajectory retention.

The separate contact-predictor service uses the same backend image and a
read-only mount of the atomically saved global settings file. Only enabled and
shown stations are eligible, independent of cones and contact toggle. It polls
for missing current generation pairs; no provider fetch, no propagation job
modification. A PostgreSQL session advisory lock permits one calculation at a
time (including multiple worker processes); claim commits before computation,
crash leaves a reclaimable running row. Server-side cursor fetches 256 samples;
recheck scope, geometry and current run every 128 samples and before publish.
Retry failures with bounded exponential delay. No new computation for a ready
matching key; hidden matching products can be reused. Missing coverage remains
explicit. The worker's health port is 8012. API/live client still use the old
snapshot implementation pending the cached read/client stages; do not treat
this commit as a completed flicker fix. Reconciliation query and full backlog
throughput still require constellation-scale qualification.

CI qualification added: deterministic scope/cadence tests and real PostgreSQL
integration for product persistence, no duplicate work on rename/show/hide or
child toggles, physical-key invalidation, new generation, durable claim recovery,
cancellation before publication, retry backoff, bounded cleanup and FK cascade.
Compose qualification verifies the dedicated predictor health endpoint. This is
not a constellation-scale throughput qualification of the contact worker.

#### GS-04D.4 cached read contract

POST /api/v1/contacts/products accepts station_ids and runs (one exact
satellite_id/run_id per satellite), no display timestamp. Uses current committed
station geometry keys and the algorithm version. Returns source provenance,
validity cutoff, coverage and windows for ready products, explicit pending,
running, error or unavailable status, missing/disabled station and unavailable
run lists. Matching old retained products may be read; missing old generations
are unavailable rather than enqueued. Ready empty windows with valid coverage
mean no contact. Bounds: 200 stations, 512 satellites, 4096 pairs, 100000
interval records per response; over-budget requests rejected explicitly.
Read-only repeatable-read transaction, no scans of trajectory samples, worker
enqueue, propagation or point geometry calculations. The same read contract is
reusable for the future timeline. Current snapshot endpoint retained for
explicit diagnostic/analysis calculations, not intended for live rendering.
Sites returns 501 for products until a compatible adapter exists.

#### GS-04D.5 cache-driven contact renderer

Single and group position responses provide actual ECEF endpoints. The live
client builds an eligibility key from committed physical station parameters
and exact displayed satellite/run IDs only; timestamp and ECEF changes do not
invalidate the key. It reads /contacts/products once for a ready scope, and
retries pending/running/error products every two seconds (transport errors
back off to five seconds). It never calls /contacts/current. Ready products
remain usable during ordinary position updates and while other pairs load;
only backend-qualified intervals, matching geometry/run and valid source age
can generate lines. A new unmatched run or changed station must wait for its
product, never inherit an old geometry. Backend interval membership is tested
at the displayed position time using binary search; no visibility calculation
in the browser. At a new generation pending products can temporarily suppress
lines, which is an explicit limitation, not ordinary frame flicker. The API
reports source freshness cutoff; wall and display time must both be valid.
Sites capability boundary remains unchanged. Browser regression observes
actual HTTP requests and verifies no snapshot requests or contact product
reloads/dropouts across advancing position frames with ready products.

#### GS-04D.6 initial scale qualification

The contact benchmark adds 5,000 distinct completed runs and eight stations
(40,000 ready product keys) to an isolated PostgreSQL fixture. It measures
read_products at 100 and 512 satellites (800 / 4,096 pairs), with 12 synthetic
windows plus coverage per product; measures idle reconciliation and one missing
key at full fixture size. CI regression budgets: 2 s cached-read p95 and 1.5 s
reconciliation p95. These are conservative engineering guards, not SLAs.
Kernel timing separately measures eight station pairs against one synthetic
14-day future + 48-hour history tiered trajectory and reports serial CPU-only
backlog estimates. This is not a full 5,000-satellite worker completion or real
orbit accuracy benchmark. Report the observed results before deciding further
optimization or operational scope limits.

#### Contact capacity policy (user decision)

Maximum 1,000 distinct monitored satellites for the entire live contact predictor,
not per station, group or request. Orbital monitoring and rendering limits are
unchanged. Individually active satellites take priority over display-leased group
members; stable ascending database ID within each tier. Released slots admit
waiting objects. The same SQL admission is applied to claims, cancellation
checks, obsolete-product retention, and cached product reads. Non-admitted
satellites are explicitly outside allocation, not geometric no-contact results.
GET /contacts/admission returns the current admitted IDs and limit. Existing
ready products outside allocation are not returned by the live product endpoint;
normal retention applies. The explicit diagnostic snapshot endpoint remains a
separate bounded tool, not a live prediction path. Per-request bounds remain
512 satellites and 4,096 pairs; the client may batch reads for the admitted scope.
The benchmark keeps 5,000 orbital objects but only seeds 8,000 admitted contact
products and tests the exclusion and slot-release boundary. This bounds satellite
count, not total station count, runtime or refresh throughput.

The live client reads the global admission list only while contacts are enabled
and stations are shown, refreshes that small list every 15 seconds independent
of simulation frames, and intersects it with the displayed satellites. The
orbital group itself is unchanged. Contact reads are sequential batches of at
most 512 satellites and 1,024 pairs; a 413 interval-budget response is bisected
until it fits or a single pair fails explicitly. Only incomplete batches are
retried; already ready batches remain cached. Excluded displayed satellites
are counted in the contact status. Allocation changes are reflected at the
next admission refresh (or scope changes); backend claim/read checks use the
current allocation immediately. This is a fixed initial capacity policy, not
a user-editable priority list. Manual priority configuration and parallel
prediction remain future improvements.

#### Native acceptance finding: distant contact endpoint clipping

Native test on b6ef85b showed NSS-9/NSS-11 distant contact lines shortening
from their satellite endpoint as the camera rotates behind the station. The
nearer ORION 3 line remained attached. This is consistent with the finite
terrain-depth projection clipping orbital geometry, while DOM/canvas satellite
markers use the camera's x/y/w without that depth rejection. Globe contacts now
use the same camera MVP as orbital markers, bypass terrain near/far z clipping,
and explicitly discard camera-to-fragment intersections with the unit Earth
sphere. Flat map rendering retains the existing projection/depth behavior.
Contact qualification, ECEF geometry, backend cache and capacity are unchanged.
The real production GLSL is tested with a synthetic perspective WebGL2 fixture
whose far plane is in front of the GEO endpoint: visible endpoint, clipped
limb, front-facing anchor, and intentional depth/occlusion negative controls.
This isolates shader correctness; repeat the actual map rotation on a native
browser before merge. Globe contact lines no longer use shared terrain depth,
so Earth masking is analytic rather than map depth-buffer based.

#### Nadir presentation follow-up (supersedes prior true-altitude-in-Nadir rule)

Single (orbit.path.mode=ground) and Group (marker_placement=nadir) use the
same surface presentation policy. Enabled, shown station markers/names remain.
Visibility volumes are suspended in Nadir even when enabled in saved settings;
returning to Orbit restores them. Controls still edit saved preferences. A
backend-qualified contact is represented by a zero-elevation shortest
geodesic arc on the display sphere from the station to the satellite subpoint
(tessellated at <=1 degree, antimeridian clipping on flat map). This is a
schematic geographic association, not the physical slant path. Surface limb
masking is based on the camera tangent plane; Orbit retains the accepted
far-altitude and finite-ray occlusion shader. No changes to product generation,
physical visibility, API scope, freshness or capacity. Switching representation
alone must not invalidate products or alter persisted station configuration.
If the subpoint coincides with the station, the surface arc has zero length.
Native visual verification is required; browser test checks mode switches,
geometry altitude, volume suspension and preference restoration.

## GS-CAT-01: ownership and provider contract

PostgreSQL registry records now distinguish custom (default, including every
existing station) from provider-managed records. A partial unique index on
(provider, provider_station_id) protects identity. Provider records store source
retrieval UTC, source URL/version, optional operator/network/status, normalized
height datum and reported constraints in provenance JSON. Provider definitions
cannot be replaced through user PUT; PATCH /{id}/enabled changes local activation
only. DELETE removes the local record and dependent products, not a remote record.
Custom CRUD remains compatible. Imported entries have no EDIT action.

The internal CatalogueStation contract accepts unknown height, elevation and
range for discovery. Registry insertion requires normalized WGS84 ellipsoid
height; provider-specific conversion/approximation policies are deferred until
the actual adapter is verified. Unknown elevation uses 0 degrees as a labelled
geometric-only fallback; unknown range is null (no range constraint, NOT known
RF capability). Provider store inserts disabled, deduplicates identity, accepts
only strictly newer source retrieval times on refresh and preserves local enabled
state. Geometry hashes already invalidate only changed physical definitions.
No external provider is registered or public import endpoint exposed in GS-CAT-01.
Sites remains custom-only, with its existing CRUD contract unchanged. Network
membership, live provider acquisition, status reconciliation and bounded bulk
import are subsequent increments of #65.

## GS-CAT-02: SatNOGS Network (individual discovery and import API)

Official contract: https://docs.satnogs.org/projects/satnogs-network/en/latest/api.html and linked OpenAPI station list/detail reference. Public reads; no credentials, scheduling or observation mutation. Source data is CC BY-SA and remains identified separately from application code; retain attribution, source URL, retrieval time, licence reference and transformations. Do not remove attribution from future previews or exports. Antenna information is descriptive source metadata, not verified compatibility. The generated schema documents numeric altitude and minimum horizon as string-valued fields; the adapter accepts finite numbers/numeric strings. Synthetic fixtures follow that contract; live JSON and upstream rate limits remain unverified. A live smoke must precede production qualification.

Read-only routes under /api/v1/ground-station-catalogue: GET /providers, GET /satnogs/search?q=...&limit=25&cursor=..., POST /satnogs/import with provider_station_id and accept_approximate_height. The server independently resolves the source identity; user-supplied coordinates and arbitrary URLs are rejected. Fixed-origin, no redirects, 10s socket timeout, 2 MiB response cap, bounded 100 records/page, 128-entry 5-minute process-local cache and 1s minimum remote request spacing (local policy, not provider limit); failures/cooldown return 503. Numeric Retry-After on HTTP 429 is respected up to 1h. Pagination reconstructs requests from bounded page/offset tokens, not remote links. Invalid records counted, not invented. Existing storage upsert guarantees initial inactive state, dedup and local activation retention.

SatNOGS setup instructions allow operator-reported elevation from public elevation websites; vertical datum cannot be established. The adapter explicitly marks the reported value as approximate geometric height and retains the original value and unknown datum. Import requires explicit acceptance of this approximation; absent height remains non-importable. This supersedes the earlier normalized-height-only rule for this explicit opt-in path. Source min_horizon is a reported mask, not RF assurance. Missing slant range remains unspecified. No automatic import, synchronization, mass activation, or catalogue UI yet; Sites remains custom-only. Full live contract, CC BY-SA version/redistribution handling, refresh status and bulk import are subsequent qualification items.

### Live qualification

Run the separate `SatNOGS live qualification` workflow on demand (after it exists on the default branch); the initial GS-CAT-02 branch also triggers it when the live smoke or adapter changes. It uses a fresh isolated PostgreSQL service, real HTTPS GETs and actual FastAPI routes. It deliberately refuses any nonempty database. No external station mutations or scheduling, no live provider dependency in normal CI. The smoke checks name and ID discovery, pagination when available, real detail resolution, explicit approximate-height consent, inactive deduplicated import, immutable geometry, activation and local removal. Upstream response shapes and request timings are logged, not raw pages. An unavailable or incompatible provider fails this separate check, not the deterministic CI suite.

The official SatNOGS API documentation links directly to the CC BY-SA 4.0 licence (https://creativecommons.org/licenses/by-sa/4.0/); source attribution, licence link and transformation notice must remain visible on catalogue previews and imported-source details, and redistribution of adapted provider data must respect ShareAlike. UI/export qualification is tracked in GS-CAT-04/06.

Live qualification #1 received HTTP JSON array rather than the OpenAPI paginated object, so the adapter now accepts both formats. Array responses support local slicing up to 10,000 records under the existing 2 MiB response cap; explicit HTTP Link rel=next is preserved and validated against the fixed origin and expected page number. Bare arrays without a next link are treated as the returned result set, not guessed to have further upstream pages. Live qualification still needs to confirm the deployed pagination behavior and actual field values. Name/ID filtering is verified locally. Smoke search terms are publicly listed station names, not synthetic definitions.

## GS-CAT-04A: individual catalogue management UI

Manager > Ground Stations has Managed and Catalogue views. Managed retains manual custom entry, edit, activation and local deletion. Catalogue discovers available providers on open; searches only on submit, supports bounded next-page requests, deduplicates results by provider identity, previews physical fields and provenance, and requires explicit acknowledgement of approximate height before import. Unknown range and mask are labelled, missing required height prevents import, already imported identities cannot be added again. Imported records appear disabled in Managed; provider-owned geometry has no edit action. Source attribution, licence, retrieval timestamp and transformation notice appear in previews and persisted source details. Antenna metadata is descriptive only. Provider strings render as escaped text and links permit only HTTP(S). Search errors do not modify registry state. No upstream calls are made by deterministic browser fixtures; real provider/storage qualification is separate. Sites explicitly returns no available catalogue providers and continues to support custom stations. Bulk network import and refresh controls remain separate increments. Native visual review remains required.

## GS-CAT-03A: ESA ESTRACK core antenna catalogue

ESA's current network overview: https://www.esa.int/about-us/directorates/operations/esa-ground-stations . Its public portal terms do not grant blanket redistribution rights, so this adapter uses the explicitly distributed NAIF SPICE technical resource instead: `estrack_v07.bsp` and `estrack_v07.tf` from the Europa Clipper archive, version 0.7 (26 November 2025). NAIF rules allow kernel use, including commercial use, with attribution; see https://naif.jpl.nasa.gov/naif/rules.html . Do not label the source CC BY-SA or redistribute ESA website content. No original kernels are bundled; derived numeric coordinates and source provenance are stored separately.

Scope is nine antenna records at the six core sites: KIR-1/KIR-2, Kourou, Santa Maria, NNO-1/NNO-2/NNO-3, Cebreros, Malargüe. Stable identity is NAIF body code. Historical and partner facilities in the kernel are intentionally excluded. No current operational status, RF range, elevation mask or scheduling capability inferred. DSA 4 is NNO-3, distinct from NNO-2. The source qualification generator checks Earth-centered ITRF93 SPK descriptors, coverage at ET=0 (J2000), WGS84 ellipsoid conversion via SpiceyPy recgeo, independent frame-angle comparison and Cartesian roundtrip. ITRF93 is treated as Earth-fixed geometry without realization/tectonic propagation; no precision navigation claim. Preserve original Cartesian position, epoch, kernel version, SHA256 hashes, actual retrieval timestamp, source links, credit and transformation note. No user-supplied geometry, unknown mask uses geometric 0°, unknown range stays unspecified. Reimport of the same version preserves original source retrieval timestamp and local activation.

Source qualification is separate from ordinary CI: `ESTRACK source qualification` workflow generates a candidate snapshot from pinned URLs and tests the offline reader. The qualified JSON is committed under `backend/app/data/estrack-v07.json`; ordinary CI requires its presence and validates its geometry. Normal CI and production do not use SPICE or call ESA/NAIF; the snapshot is loaded from the packaged app directory. A subsequent snapshot revision requires explicit source review and qualification. Individual search/import uses the same API and UI as SatNOGS. No live station health, bulk import or new Sites support. Native validation remains pending.

Source format qualification observed the legacy NAIF/DAF SPK header. The generator uses CSPICE getfat for format validation and spkpvn for native segment evaluation. Earth-centered ITRF93 and EARTH_FIXED (identity mapping explicitly documented in the v07 FK) are the only accepted frame codes; native descriptor frame is retained in provenance. No inertial frame transformation is performed.

Source qualification #3 (run 49297181405, source head 66cc2d3, 2026-12-14): all nine Earth-centered type-8 SPK segments in EARTH_FIXED (10081) verified at ET=0, FK orientation and WGS84 reconstruction PASS; all four offline adapter tests PASS with generated data. Snapshot recovered verbatim in numeric/string values from the marked qualification job output, independently checked for identity and Cartesian reconstruction, and committed. Source SPK SHA256 `c218cc3db248cd9f019000ff63d845274581b307129683bd5ca9df47d2bd6f4a`; FK SHA256 `69e8b44eb1bd6cf8e4cca9a4493e8668ad1ac227f4dbdbb7ddbb284e52d7b35e`. Maximum reconstruction residual on committed numeric values 1.640e-9 m (floating-point consistency, not physical accuracy). Native visual validation remains separate.


## GS-CAT persistent catalogue and browser (CAT-P01–10)

The persistent PostgreSQL catalogue supersedes the interactive remote-search path described in GS-CAT-02. Native acquisition and persistence were qualified on bfa7ff2 (9 ESTRACK and 4627 SatNOGS definitions, 7 rejected source records; cached browse 22.46 ms). Refresh is independent of managed registry state. Source and published-image Compose enable automatic acquisition by default; GS_CATALOGUE_AUTO_REFRESH=false disables automatic SatNOGS acquisition (manual refresh remains supported). ESTRACK is always seeded from its offline snapshot.

Settings > Ground Stations > Ground Station Catalogues exposes per-provider counts, rejected counts, status, last successful refresh, stale status and errors, with individual and global refresh requests. Status is polled only while the panel is mounted. A successful refresh request is not equivalent to successful acquisition; observe each provider status. Previous valid snapshots survive refresh failures. Sites remains custom-only.

Manager > Ground Stations > Catalogue supports opening an unfiltered picker without typing, explicit search submission and incremental pages of 25 records. Checkboxes retain selected `(provider, provider_station_id)` identities across filters, loaded pages and provider changes, with a separate selected-station list, previews and removal/clear actions. Select all listed selects only loaded rows, not unseen records. The individual preview and import path remains available. The reported rejected count is snapshot-wide, not accumulated per page. A changed snapshot invalidates old pagination cursors; submit search again to restart browsing. Native qualification of CAT-P07–10 remains required.


Import Selected processes the full mixed-provider selection. Import All is independent of search and pagination and operates on the entire current provider snapshot; confirmation displays its definition count and pins the generation. If the generation changes before submission the server rejects the request and a fresh confirmation is required. Approximate heights require explicit batch consent; absent heights, unavailable identities, and duplicate imports are reported as skipped. Bulk imports never update an existing identity or its activation; new records are disabled. Bulk imports now report genuine committed progress (processed, imported, skipped and failed) via an opt-in NDJSON response stream. The server captures definitions in one generation-validated statement snapshot, commits bounded batches of up to 100 and emits monotonically increasing counts only after each batch commits. The final result contains each identity's outcome. The existing JSON API remains available without streaming. A dropped connection can leave committed batches in the registry; retry is insert-only and skips existing identities. The UI refreshes Managed on success or error. This is not a durable background job and does not provide automatic resume after browser/process restart. The Sites runtime remains custom-only.

Managed station filters cover name/ID, provider and activation, with 25 rows per page. Provider geometry is read-only; activation and individual volume visibility are separate controls. Settings contains global display preferences and catalogue maintenance only. Registry activation, plus the global station layer gate, is the authoritative scope for both renderer and prediction worker; legacy hidden-marker IDs are ignored by both. Disabled stations do not receive new predictions; activation changes during prediction invalidate an in-flight product. Existing valid cached products may be reused on re-enabling a station. Per-station volume visibility does not control contact prediction.

Qualification record: CI #582 (e45ac31) passed frontend lint/build, backend, performance, PostgreSQL migration and bulk-import integration, production images, Compose, core and volumes. The contacts shard failed because the worker still honored legacy hidden-marker IDs while the UI used activation. Commit eca8192 aligns the worker with activation and updates lifecycle regression tests; commit 1a9e1b4 extends Chromium coverage for cross-provider identity, loaded-row selection, generation-bound Import All, and managed pagination/filtering. Full CI and native qualification remain pending for these changes.

CI #585 confirmed the contact scope regression was corrected (test_ui_017 and test_ui_019 pass); test_ui_020 alone timed out on the provider dropdown's accessible name. Commit a992603 adds explicit names to provider/activation selectors. CI #586 passed all ten jobs at a992603, including the full catalogue selection/import and managed registry browser scenario. Streamed progress is the next increment and requires a fresh CI and native qualification. Existing JSON import clients retain the single-transaction behavior.


### Native validation and CAT-P10C manager UX (2026-12-20)

User-reported PR #73 native results for expected 9c5870b (actual commit and browser not recorded): N01 PASS (SatNOGS 4632 and ESTRACK 9); N02, N03, N05–N10, N12 PASS; N08 skipped all 175 on repeated import; N09 functional PASS with visual inconsistency in managed search and pagination; N11 PASS except contact-specific aspect N/A; N04 pending; N13 N/A (reason not recorded). Total 11 PASS, 0 FAIL, 1 N/A, 1 pending. CI #587 passed 10/10; native closure still requires the pending check and requalification of the new controls.

User requested Custom as a provider in the Catalogue selector, with manual creation only there. Managed lists, filters, edits existing custom stations, activates, changes volume preferences and removes registered records. Existing provider definitions remain read-only. The custom provider is a UI option, not an external catalogue or a change to stored origin. Cross-provider selection survives a switch to Custom. Managed search/filter/pagination use the same typography and controls as Catalogue.

Managed bulk actions support all registered stations or all records matching current filters, across pagination. Default is matching filters; both scopes display counts and require explicit confirmation. Activation uses a single bounded ID-list update (PostgreSQL and visitor-scoped Sites D1), independent of volume display. Bulk volume preferences are persisted in existing settings using one update; neither operation mutates provider definitions. Newly imported provider records remain inactive until explicitly enabled. Large active station sets can increase prediction/rendering load, so confirm scope before enabling. No automatic mass activation. Automated and native qualification required.
