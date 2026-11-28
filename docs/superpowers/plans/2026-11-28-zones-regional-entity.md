# Swimming Zones (Regional entity) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a first-class Zone (regional body) entity with club-style pages, a Regional meet classification that tags meets to a zone, and pre-seeded division lists for Egypt/Tunisia/Algeria/Morocco.

**Architecture:** A new `zones` Django app holds `Zone`/`ZoneBoardMember`/`ZoneTrophy`, kept out of the `teams` table so no team aggregate changes. `Team.zone` (member clubs) and `Championship.zone` (classified meets) are nullable FKs into it. Zone analytics endpoints reuse the existing team helper functions per member club and merge. The frontend mirrors the academies pages and the import classification UI, gated by a `zones` feature flag.

**Tech Stack:** Django 4 + DRF (ViewSets), React + Vite, axios client. Backend tests `django.test.TestCase` run with `DEBUG=True`.

**Spec:** `docs/superpowers/specs/2026-11-28-zones-regional-entity-design.md`

## Global Constraints

- Local dev/tests REQUIRE `DEBUG=True` (otherwise SECRET_KEY RuntimeError): `DEBUG=True backend/.venv/bin/python backend/manage.py test <app>`.
- Security model: reads public, writes need JWT. New viewsets use `IsAuthenticatedOrReadOnly` (+ default SessionAuthentication for tests). Admin-only writes for zones (zones are not owner-managed in this scope).
- Image uploads validate via `core.uploads.validate_image(uploaded_file)` → returns error string or None.
- Brand color tokens only (theme.css); never invent hex. Name the Law of UX that drives a UI decision.
- Never add Claude attribution to commits.
- Manual admin edits always win over import/auto values (`feedback_manual_overrides_win`).
- API lives under `/api/v1/`; the axios client base already includes it, so client paths are `/zones/…`.
- Deploy after the feature: push `modernist` (Railway auto-migrate via `start.sh`), confirm Railway SUCCESS, deploy Firebase, let Vercel auto-deploy.

## Review Focus

- **Empty zone** (no member clubs, no classified meets): `/zones/:id/profile/` and the page must render empty tabs, not 500 or blank crash. → Task 4 test.
- **Regional meet with no zone chosen**: confirm must save the meet with `zone=NULL` (zone is optional). → Task 6 test.
- **Zone deleted while clubs/meets point to it**: `on_delete=SET_NULL` — clubs and meets survive with `zone=NULL`, no cascade data loss. → Task 3 test.
- **Seed re-run / name collision within a country**: seed migration is idempotent on `(country, name)`; running twice adds no duplicates. → Task 5 test.
- **`/zones/?country=<id>` for a country with no zones**: returns `[]`/empty page, not an error. → Task 2 test.

---

## Task 1: `zones` app — models + migration

**Files:**
- Create: `backend/zones/__init__.py`, `backend/zones/apps.py`, `backend/zones/models.py`, `backend/zones/admin.py`
- Create: `backend/zones/migrations/__init__.py`
- Modify: `backend/arabswim/settings.py` (add `'zones'` to `INSTALLED_APPS`)
- Test: `backend/zones/tests.py`

**Interfaces:**
- Produces: `zones.models.Zone` (fields per spec §3.1, `unique_together=('country','name')`, `ordering=['country','name']`, FK `country → core.Country` PROTECT), `zones.models.ZoneBoardMember` (FK `zone`, fields `name, role, photo[zones/board/], email, phone, bio, order`, `ordering=['order','id']`), `zones.models.ZoneTrophy` (FK `zone`, fields `name, year`, `ordering=['-year']`).

- [ ] **Step 1: Write the failing test** in `backend/zones/tests.py`

```python
class ZoneModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.eg = Country.objects.create(name='Egypt', code='EG')
    def test_unique_together_country_name(self):
        Zone.objects.create(country=self.eg, name='Cairo')
        with self.assertRaises(IntegrityError):
            Zone.objects.create(country=self.eg, name='Cairo')
    def test_board_and_trophy_relate_to_zone(self):
        z = Zone.objects.create(country=self.eg, name='Alexandria')
        ZoneBoardMember.objects.create(zone=z, name='A. Hassan', role='President')
        ZoneTrophy.objects.create(zone=z, name='Regional Cup', year=2024)
        self.assertEqual(z.board_members.count(), 1)
        self.assertEqual(z.trophies.count(), 1)
```

- [ ] **Step 2: Run to verify it fails** — `DEBUG=True backend/.venv/bin/python backend/manage.py test zones -v1` → FAIL (no module `zones`).
- [ ] **Step 3: Implement** the three models in `backend/zones/models.py` per the Interfaces block and spec §3.1–3.3 (`related_name='board_members'` and `related_name='trophies'` on the zone FKs). Add `ZonesConfig` in `apps.py`, register all three in `admin.py`, add `'zones'` to `INSTALLED_APPS`.
- [ ] **Step 4: Make migration** — `DEBUG=True … manage.py makemigrations zones` → creates `0001_initial.py`.
- [ ] **Step 5: Run tests** → PASS.
- [ ] **Step 6: Commit** — `git add backend/zones backend/arabswim/settings.py && git commit -m "zones: Zone, ZoneBoardMember, ZoneTrophy models"`

---

## Task 2: Zone serializers, viewsets, URLs

**Files:**
- Create: `backend/zones/serializers.py`, `backend/zones/urls.py`
- Modify: `backend/zones/views.py`, `backend/arabswim/urls.py` (add `path('api/v1/', include('zones.urls'))`)
- Test: `backend/zones/tests.py`

**Interfaces:**
- Consumes: `zones.models.*` (Task 1); `core.serializers.CountrySerializer`; `core.uploads.validate_image`; `core.social.clean_social_fields`.
- Produces (routes under `/api/v1/`):
  - `ZoneViewSet` → `zones` router prefix: list/retrieve/create/update/destroy; `get_queryset()` filters `?country=<id>`; `pagination_class = None`; `parser_classes=[MultiPartParser, FormParser, JSONParser]`; `search_fields=['name']`.
  - `get_serializer_class()`: list→`ZoneListSerializer` (`id, name, country, country_detail, logo, banner, founded_year`), create/update→`ZoneCreateUpdateSerializer` (mirror `TeamCreateUpdateSerializer` incl. socials + embedded `trophies_data` JSON string handling + `clean_social_fields`), else `ZoneDetailSerializer` (`__all__` + `country_detail` + `trophies`).
  - `@action upload_logo` / `upload_banner` (post, validate_image, set + save, return `.url`).
  - `ZoneBoardMemberViewSet` → `zone-board-members` prefix; `serializer_class=ZoneBoardMemberSerializer` (`validate_photo` via validate_image); `get_queryset()` filters `?zone=`; `pagination_class=None`.

- [ ] **Step 1: Write failing tests** in `backend/zones/tests.py`

```python
class ZoneApiTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EG')
        self.admin = User.objects.create_user('a', role='ADMIN'); self.admin.is_staff=True; self.admin.save()
    def test_list_filter_by_country_empty_ok(self):
        other = Country.objects.create(name='Qatar', code='QA')
        Zone.objects.create(country=self.eg, name='Cairo')
        res = self.client.get(f'/api/v1/zones/?country={other.id}')
        self.assertEqual(res.status_code, 200); self.assertEqual(res.json(), [])
    def test_anonymous_cannot_create(self):
        res = self.client.post('/api/v1/zones/', {'name':'X','country':self.eg.id})
        self.assertIn(res.status_code, (401,403))
    def test_admin_creates_zone(self):
        self.client.force_login(self.admin)
        res = self.client.post('/api/v1/zones/', {'name':'Giza','country':self.eg.id})
        self.assertEqual(res.status_code, 201)
    def test_zone_board_crud_filtered_by_zone(self):
        z = Zone.objects.create(country=self.eg, name='Suez')
        self.client.force_login(self.admin)
        self.client.post('/api/v1/zone-board-members/', {'zone':z.id,'name':'N','role':'President'})
        res = self.client.get(f'/api/v1/zone-board-members/?zone={z.id}')
        self.assertEqual(len(res.json()), 1)
```

- [ ] **Step 2: Run to verify fail** — `… test zones.tests.ZoneApiTests -v1` → 404/500 (no routes).
- [ ] **Step 3: Implement** serializers in `zones/serializers.py` (mirror `teams/serializers.py` shapes named above), viewsets in `zones/views.py`, a `DefaultRouter` in `zones/urls.py` registering `zones`, `zone-board-members`, and wire `path('api/v1/', include('zones.urls'))` into the root urlconf. Writes `IsAuthenticatedOrReadOnly`; create/update/destroy/upload gated to admin via `core.permissions.is_admin`.
- [ ] **Step 4: Run tests** → PASS.
- [ ] **Step 5: Commit** — `git commit -m "zones: serializers, viewsets, routes"`

---

## Task 3: `Team.zone` + `Championship.zone` FKs

**Files:**
- Modify: `backend/teams/models.py` (add `zone` FK), `backend/championships/models.py:55-59` area (add `zone` FK), `backend/championships/serializers.py` (`ChampionshipListSerializer` fields + `zone_name`), `backend/championships/views.py` (`ChampionshipViewSet.queryset` select_related `'zone'`)
- Migrations: `backend/teams/migrations/*`, `backend/championships/migrations/*`
- Test: `backend/championships/tests.py` (or a new zones integration test)

**Interfaces:**
- Produces: `Team.zone` (`FK zones.Zone, SET_NULL, null, blank, related_name='clubs'`); `Championship.zone` (`FK zones.Zone, SET_NULL, null, blank, related_name='championships'`); `ChampionshipListSerializer` gains `zone` + `zone_name = CharField(source='zone.name', read_only=True, allow_null=True)`.

- [ ] **Step 1: Write failing tests**

```python
def test_championship_zone_set_null_on_zone_delete(self):
    z = Zone.objects.create(country=self.eg, name='Cairo')
    c = Championship.objects.create(name='M', date='2025-01-01', pool='LCM', country=self.eg, zone=z)
    z.delete(); c.refresh_from_db()
    self.assertIsNone(c.zone_id)
def test_list_serializer_exposes_zone_name(self):
    z = Zone.objects.create(country=self.eg, name='Giza')
    Championship.objects.create(name='M2', date='2025-01-02', pool='LCM', country=self.eg, zone=z)
    res = self.client.get('/api/v1/championships/')
    row = [r for r in res.json().get('results', res.json()) if r['name']=='M2'][0]
    self.assertEqual(row['zone_name'], 'Giza')
```

- [ ] **Step 2: Run to verify fail** → FAIL (no `zone` field).
- [ ] **Step 3: Implement** both FKs, add `zone`/`zone_name` to `ChampionshipListSerializer.fields`, add `'zone'` to the viewset `select_related`. `ChampionshipDetailSerializer` is `__all__` so `zone` is writable automatically.
- [ ] **Step 4: makemigrations teams championships** then run tests → PASS.
- [ ] **Step 5: Commit** — `git commit -m "zones: Team.zone + Championship.zone FKs"`

---

## Task 4: Zone profile aggregation endpoints

**Files:**
- Modify: `backend/zones/views.py` (add `@action` detail methods on `ZoneViewSet`), `backend/zones/serializers.py` if a payload serializer helps
- Reference: `backend/teams/views.py` roster/medal helpers (`_roster_ids`, `_full_report_results`, `_full_report_medals`, records/stats logic)
- Test: `backend/zones/tests.py`

**Interfaces:**
- Consumes: `Team.objects.filter(zone=zone)` (member clubs); the team helper functions, called per member club and merged.
- Produces detail actions on `ZoneViewSet` (all `@action(detail=True, methods=['get'])`):
  - `profile` → `{zone, clubs:[...], roster:[...swimmers...], meets:[...classified championships...], medal_counts:{gold,silver,bronze,total}}`. Roster = de-duplicated union of each member club's roster; medal_counts = summed. Meets = `Championship.objects.filter(zone=zone, is_published=True)`.
  - `records` → merge each member club's records, keep best per `(event, sex)` — shape identical to `/teams/:id/records/` so `RecordsTab` consumes it unchanged.
  - `medals` → concatenation of member clubs' medal rows (shape identical to `/teams/:id/medals/`).
  - `ranking` → rank zones **within the same country** by total medals (shape identical to team `ranking`: ordered `[{zone_name, rank, gold, silver, bronze, total, is_current}]`).

- [ ] **Step 1: Write failing tests**

```python
def test_profile_rolls_up_member_clubs_and_is_empty_safe(self):
    z = Zone.objects.create(country=self.eg, name='Cairo')
    empty = self.client.get(f'/api/v1/zones/{z.id}/profile/')
    self.assertEqual(empty.status_code, 200)
    self.assertEqual(empty.json()['roster'], [])
    # two clubs tagged into the zone, each with a swimmer+result
    ...  # create clubs with zone=z, swimmers, results, a classified championship
    res = self.client.get(f'/api/v1/zones/{z.id}/profile/').json()
    self.assertEqual(len(res['clubs']), 2)
    self.assertEqual(len(res['roster']), 2)
    self.assertEqual(res['medal_counts']['total'], expected_total)
def test_meets_are_zone_classified_only(self):
    ...  # a championship with zone=z appears, one without does not
```

- [ ] **Step 2: Run to verify fail** → FAIL (no `profile` action).
- [ ] **Step 3: Implement** the actions, reusing team helpers per member club and merging. Guard every aggregation against zero member clubs (empty lists, zeroed counts) — see Review Focus.
- [ ] **Step 4: Run tests** → PASS.
- [ ] **Step 5: Commit** — `git commit -m "zones: profile/records/medals/ranking aggregation endpoints"`

---

## Task 5: Seed migration — divisions, Regional classification, feature flag

**Files:**
- Create: `backend/zones/seed.py` (a `seed_divisions()` helper), `backend/zones/migrations/0002_seed_zones.py` (data migration, `dependencies` on `zones 0001`, `championships` latest, `core` latest)
- Modify: `backend/championships/management/commands/seed_classifications.py` (add `'Regional'` entry), `backend/core/views.py:98` (`FEATURE_KEYS` add `'zones'`)
- Test: `backend/zones/tests.py`

**Interfaces:**
- Produces: `Zone` rows for every division in spec Appendix A whose `core.Country` exists (idempotent `get_or_create(country=…, name=…)`); a `Classification.objects.get_or_create(name='Regional')`; a `SiteFeature.objects.get_or_create(key='zones', defaults={'enabled': False})`. Countries matched by ISO code: EG, TN, DZ, MA.

- [ ] **Step 1: Write failing test**

```python
class ZoneSeedTests(TestCase):
    def test_seed_is_idempotent_and_counts_match(self):
        from zones.seed import seed_divisions
        Country.objects.create(name='Egypt', code='EG')
        seed_divisions(); seed_divisions()  # twice
        self.assertEqual(Zone.objects.filter(country__code='EG').count(), 27)
        self.assertTrue(Classification.objects.filter(name='Regional').exists())
        self.assertFalse(SiteFeature.objects.get(key='zones').enabled)
```

- [ ] **Step 2: Run to verify fail** → FAIL (no `zones.seed`).
- [ ] **Step 3: Implement** `seed_divisions()` holding the Appendix-A lists keyed by country code (EG 27, TN 24, DZ 58, MA 12), the Regional `get_or_create`, and the `SiteFeature` row. The data migration imports and calls it (via `RunPython`, no-op reverse). Add `'Regional'` to the command's `CLASSIFICATIONS` dict and `'zones'` to `FEATURE_KEYS`. (Country code field name: confirm against `core.models.Country` — the map above assumes `code`.)
- [ ] **Step 4: Run tests** → PASS. Then `… manage.py migrate zones` on a scratch DB to confirm the migration runs clean.
- [ ] **Step 5: Commit** — `git commit -m "zones: seed divisions + Regional classification + zones flag"`

---

## Task 6: Importer — persist `zone` on confirm

**Files:**
- Modify: `backend/importer/services.py` (`confirm_import`, `champ_kwargs` build ~lines 1135–1201)
- Test: `backend/importer/tests.py` (or `zones/tests.py` integration)

**Interfaces:**
- Consumes: `championship_details` dict now may carry `zone` (a Zone id, or ''/None).
- Produces: `champ_kwargs['zone_id'] = int(zone) if zone else None` so created championships store the zone; existing-meet path leaves a manually set zone untouched.

- [ ] **Step 1: Write failing test**

```python
def test_confirm_creates_meet_with_zone(self):
    z = Zone.objects.create(country=self.eg, name='Cairo')
    # drive confirm_import with championship_details={..., 'zone': z.id}
    ...  # assert the created Championship has zone_id == z.id
def test_confirm_without_zone_is_null(self):
    ...  # championship_details with no zone → created meet zone_id is None, no error
```

- [ ] **Step 2: Run to verify fail** → FAIL (zone ignored).
- [ ] **Step 3: Implement** reading `championship_details.get('zone')` into `champ_kwargs['zone_id']`, mirroring the classification block. Coerce '' → None.
- [ ] **Step 4: Run tests** → PASS.
- [ ] **Step 5: Commit** — `git commit -m "zones: importer persists meet zone on confirm"`

---

## Task 7: Frontend API client `api/zones.js`

**Files:**
- Create: `modernist/src/api/zones.js`

**Interfaces:**
- Produces (import `api from './client'`): `getZones(params)` → `GET /zones/`; `getZone(id)` → `GET /zones/${id}/`; `getZoneProfile(id)` → `GET /zones/${id}/profile/`; `getZoneRecords(id)`, `getZoneMedals(id)`, `getZoneRanking(id)`; `createZone(data)`/`updateZone(id,data)` (multipart); `deleteZone(id)`; `uploadZoneLogo(id,file)`/`uploadZoneBanner(id,file)`; `getZoneBoard(params)`/`createZoneBoardMember`/`updateZoneBoardMember`/`deleteZoneBoardMember` → `/zone-board-members/`.

- [ ] **Step 1: Implement** mirroring `api/academies.js` + the board fns from `api/teams.js`, with the paths above.
- [ ] **Step 2: Commit** — `git commit -m "zones: frontend api client"`

---

## Task 8: Feature flag + routing + nav plumbing

**Files:**
- Modify: `modernist/src/featureRegistry.jsx` (add `['zones','Zones']` to the `pages` group), `modernist/src/components/Layout.jsx` (NAV People group add `['Zones','/zones']` after Academies; `FEATURE_PATHS` add `'/zones':'zones'`), `modernist/src/App.jsx` (import `Zones`/`ZoneProfile`, add the two `RequireFeature flag="zones"` routes)

**Order:** do this task AFTER Tasks 9–10 so the imported page files exist.

- [ ] **Step 1:** Add the registry entry, nav entry + `FEATURE_PATHS` key, and the two routes.
- [ ] **Step 2:** `cd modernist && npx vite build` → builds clean.
- [ ] **Step 3: Commit** — `git commit -m "zones: feature flag, nav link, routes"`

---

## Task 9: `Zones.jsx` list page

**Files:**
- Create: `modernist/src/pages/Zones.jsx`

**Interfaces:**
- Consumes: `getZones({page_size:300})`, `getCountries()`; `PageHead`, `FilterBar`, `Flag`, `Pic`, `useAuth`.
- Produces: default export `Zones()`.

- [ ] **Step 1: Implement** mirroring `Academies.jsx` but single-source (`getZones` only): country-grouped grid (`minmax(280px,1fr)`), accent/case-folded search over name+country, a country `<select>` built only from countries that have zones (shown when `>1`), admin "+ Add zone" opening a `ZoneModal` (inline, mirror `AcademyModal`). Cards `<Link to={/zones/${id}}>` with `ClubLogo`/`Pic`, name, `<Flag>`+country, description. Laws of UX: Common Region + Proximity (country groups), Jakob's Law (same card as Academies), Prägnanz (simple cards).
- [ ] **Step 2:** `npx vite build` clean.
- [ ] **Step 3: Commit** — `git commit -m "zones: Zones list page"`

---

## Task 10: `ZoneProfile.jsx`

**Files:**
- Create: `modernist/src/pages/ZoneProfile.jsx`

**Interfaces:**
- Consumes: `getZoneProfile`, `getZoneRecords`, `getZoneMedals`, `getZoneRanking`, `getZoneBoard` (Task 7); reused widgets `RosterGrid`, `RecordsTab`, `MedalStandings`, `ClubLogo`/`Pic`, `FedHeroPhoto`, `SubTabs`, `TabHeading`; `updateZone`/`uploadZoneLogo/Banner` for the edit modal.
- Produces: default export `ZoneProfile()`; `const { id } = useParams()`.

- [ ] **Step 1: Implement** mirroring `TeamDetail.jsx`'s shell (hero + tab bar + admin edit modal) with tabs: **Overview** (hero, counts: clubs/swimmers/meets, trophies from `zone.trophies` via the embedded list, board summary), **Clubs** (member-club cards from `profile.clubs`), **Swimmers** (`RosterGrid` from `profile.roster`), **Meets** (classified `profile.meets` as meet cards linking `/meets/:id`), **Records** (`RecordsTab` from `getZoneRecords`), **Medals** (`MedalStandings` from `getZoneMedals`, ranking from `getZoneRanking`), **Board** (inline board render + admin `ZoneBoardModal` posting to the zone board endpoint). Every tab hides (not empties) when its data source is empty. Statistics/Depth/Progression/Prediction/Compare are intentionally omitted (see plan preamble notes). Laws of UX: Jakob's Law (same layout as club pages), Von Restorff (one primary action — Edit — per screen).
- [ ] **Step 2:** `npx vite build` clean; load `/zones/:id` for a seeded zone with 0 clubs to confirm empty-safe render.
- [ ] **Step 3: Commit** — `git commit -m "zones: ZoneProfile page"`

---

## Task 11: Import.jsx — Regional → Country → Zone dropdown

**Files:**
- Modify: `modernist/src/pages/Import.jsx` (champForm init ~L25, state + load ~L152/183, Classification section ~L1140–1165, apply-to-all copy ~L164–176)

**Interfaces:**
- Consumes: `getZones({country})` (Task 7); existing `champForm.country`, `champForm.classification`; `classifications` state (to detect the "Regional" row by name).

- [ ] **Step 1: Implement**
  - Add `zone: ''` to the `champForm` initial object.
  - Add `zones`/`setZones` state; load the chosen country's zones when `champForm.country` changes AND the selected classification's name is `Regional` (look the id up in `classifications`); clear `zone` when country changes.
  - Render a Zone `<select id="imp-zone">` in the Classification section, shown only when the selected classification is Regional; disabled with a hint ("Pick a country first") until `champForm.country` is set; `onChange={e => setChampForm({ zone: e.target.value })}`.
  - Add `zone: src.zone` to `applyClassificationToAllIncluded`'s copied fields.
  - No confirm payload change needed — `champForm` is sent whole as `championship_details`; backend Task 6 reads `zone`.
  Laws of UX: Hick's Law (zone list scoped to the chosen country, not all zones), Jakob's Law (same dropdown pattern as the existing classification selects).
- [ ] **Step 2:** `npx vite build` clean.
- [ ] **Step 3: Commit** — `git commit -m "zones: import Regional country-to-zone dropdown"`

---

## Task 12: Full test pass + deploy + visual verify

- [ ] **Step 1:** `DEBUG=True backend/.venv/bin/python backend/manage.py test zones championships teams importer 2>&1 | tail -30` → all pass.
- [ ] **Step 2:** `cd modernist && npx vite build` → clean.
- [ ] **Step 3: Deploy** — push `modernist`; wait for Railway deploy SUCCESS (migrate runs the seed migration); `cd modernist && npx vite build && firebase deploy --only hosting --project aqua-athletic-41fad`; Vercel auto-deploys. Wait out the ~2–3 min backend restart before live checks.
- [ ] **Step 4: Visual verify** (per `feedback_verify_visually`, desktop + phone): enable the `zones` flag as admin; open `/zones` (seeded Egypt divisions show), open a zone profile (empty-safe), import a test meet classified Regional and confirm the zone attaches and shows on the zone's Meets tab.
- [ ] **Step 5: Commit** any fixes from verification.

---

## Notes / deviations from spec (for reviewer)

- **Trophies**: ZoneTrophy model exists but is edited embedded via `trophies_data` on the zone PATCH (matching how clubs actually edit trophies); no standalone trophy endpoint.
- **Statistics / Depth / Progression / Prediction / Compare tabs**: omitted from `ZoneProfile` for this iteration. `StatisticsTab` is a non-exported local component in `TeamDetail.jsx` and `DepthTab`/`ProgressionTab`/`PredictionTab` hardcode `/teams/` paths; reusing them needs an extraction refactor out of scope here. Core parity ships (Overview, Clubs, Swimmers, Meets, Records, Medals, Board).
