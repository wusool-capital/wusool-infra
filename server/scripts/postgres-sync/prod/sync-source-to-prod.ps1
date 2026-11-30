param(
  [string]$SourceApiKey = $env:SOURCE_ATTIO_API_KEY,
  [string]$DatabaseUrl = $env:DATABASE_URL,
  [switch]$Apply,
  [switch]$StrictIsTest
)

# Prod's equivalent of the removed ../dev/sync-postgres.ps1, but sourced
# from SOURCE Attio's own custom objects (organizations/person/deal, built by
# infrastructure/crm-sync/scripts/source-attio/) and the buyer_role/seller_role
# lists on them -- NOT from DEV Attio. Prod is deliberately not wired to DEV
# Attio at all; it mirrors the SOURCE custom objects directly, one hop
# shorter than the DEV path.
#
# Consequences of that one-hop difference from sync-postgres.ps1:
# - attio_id here is the SOURCE custom object's own record_id, not DEV's.
# - No `users` table population: SOURCE has no custom "user" object (no
#   workspace_members-equivalent to migrate), so owner_attio_id is always
#   left NULL here -- there is nothing to resolve it against. If a users
#   table entry is ever added for prod, this is the place to wire it in.
# - `deal` is the SOURCE custom object's slug (singular) -- "deals" is the
#   native object slug, not this one.
# - Field names differ in a few places from DEV's copy (confirmed live
#   against SOURCE, 2026-08-29): organizations.connection_strength (not
#   "strongest_connection_strength"), people.email (single text, not
#   "email_addresses"), people.role (already multiselect there).
#
# One SOURCE workspace serves both environments since 2026-09-07, so every
# fetch below drops records flagged is_test. Only an explicit true is
# dropped: an unset checkbox reads as production, which is the state of every
# record migrated before that date -- requiring an explicit false would make
# this script fetch almost nothing and then have the reconciliation below
# delete the production database. Each entity prints how many it excluded and
# how many are still unstamped; -StrictIsTest turns a nonzero unstamped count
# into a failure, for once the stamping run has been done.

$ErrorActionPreference = "Stop"
if ([string]::IsNullOrWhiteSpace($SourceApiKey)) { throw "Missing SOURCE_ATTIO_API_KEY." }
if ($Apply -and [string]::IsNullOrWhiteSpace($DatabaseUrl)) { throw "Missing DATABASE_URL." }
if (-not (Get-Command py -ErrorAction SilentlyContinue)) { throw "Python launcher 'py' was not found." }

$env:WUSOOL_SOURCE_ATTIO_API_KEY = $SourceApiKey.Trim()
$env:WUSOOL_DATABASE_URL = $DatabaseUrl
$env:WUSOOL_SYNC_APPLY = if ($Apply) { "1" } else { "0" }
$env:WUSOOL_STRICT_IS_TEST = if ($StrictIsTest) { "1" } else { "0" }

try {
@'
import json, os, sys, time, urllib.error, urllib.request

APPLY = os.environ.get("WUSOOL_SYNC_APPLY") == "1"
STRICT = os.environ.get("WUSOOL_STRICT_IS_TEST") == "1"
KEY = os.environ["WUSOOL_SOURCE_ATTIO_API_KEY"]
BASE = "https://api.attio.com/v2"
HEADERS = {"Authorization": f"Bearer {KEY}", "Accept": "application/json", "Content-Type": "application/json"}

def request(method, path, body=None):
    payload = None if body is None else json.dumps(body).encode()
    for attempt in range(8):
        try:
            req = urllib.request.Request(BASE + path, data=payload, headers=HEADERS, method=method)
            with urllib.request.urlopen(req, timeout=90) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as exc:
            if exc.code != 429 and exc.code < 500: raise
            if attempt == 7: raise
            time.sleep(min(90, 15 * (attempt + 1)))

def pages(path):
    result, offset = [], 0
    while True:
        batch = request("POST", path, {"limit": 500, "offset": offset}).get("data", [])
        result.extend(batch)
        if len(batch) < 500: return result
        offset += 500

def vals(record): return record.get("values") or record.get("entry_values") or {}
def items(v, slug): return [x for x in (v.get(slug) or []) if x.get("active_until") is None]
def first(v, slug):
    xs = items(v, slug)
    if not xs: return None
    x = xs[0]
    for path in (("value",), ("option","title"), ("status","title"), ("email_address",), ("domain",), ("timestamp",), ("date",)):
        cur = x
        for key in path:
            cur = cur.get(key) if isinstance(cur, dict) else None
        if cur is not None: return cur
    return None
def titles(v, slug):
    out=[]
    for x in items(v, slug):
        value=(x.get("option") or {}).get("title") or (x.get("status") or {}).get("title") or x.get("value")
        if value is not None and value not in out: out.append(str(value))
    return out
def ref(v, slug):
    xs=items(v,slug)
    return (xs[0].get("target_record_id") if xs else None)
def actor(v, slug):
    xs=items(v,slug)
    if not xs:return None
    return xs[0].get("referenced_actor_id") or xs[0].get("workspace_member_id")
def boolean(v, slug):
    value=first(v,slug)
    if value is None:return None
    if isinstance(value,bool):return value
    return str(value).lower() in ("true","yes","1","checked")
def number(v, slug):
    value=first(v,slug)
    if value in (None,""):return None
    try:return float(value)
    except:return None
def integer(v, slug):
    value=number(v,slug)
    return None if value is None else int(value)
def money(v, slug):
    xs=items(v,slug)
    if not xs:return None
    x=xs[0]; amount=x.get("currency_value",x.get("value")); currency=x.get("currency_code",x.get("currency"))
    if amount in (None,""):return None
    return {"amount":amount,"currency":currency}
def record_id(r): return str((r.get("id") or {}).get("record_id") or r.get("record_id") or "")
def entry_id(r): return str((r.get("id") or {}).get("entry_id") or r.get("entry_id") or "")
def parent_id(r):
    value=r.get("parent_record_id")
    return str((value or {}).get("record_id") if isinstance(value,dict) else value or (r.get("id") or {}).get("record_id") or "")
def raw(value): return json.dumps(value,ensure_ascii=False)
def domains(v):
    value=first(v,"domains")
    if isinstance(value,list):return value
    return [x.strip() for x in str(value or "").split(",") if x.strip()]
def emails(v):
    value=first(v,"email")
    return [value] if value else []

def prod_only(records, label):
    kept=[r for r in records if boolean(vals(r),"is_test") is not True]
    unstamped=sum(1 for r in kept if boolean(vals(r),"is_test") is None)
    excluded=len(records)-len(kept)
    print(f"{label:16} fetched={len(records)} test_excluded={excluded} unstamped={unstamped}")
    # Same shape as the "SOURCE returned zero X" guards further down: the
    # reconciliation deletes whatever is not fetched, and deals/buyer_roles/
    # seller_roles are hard deletes with no removed_at, so an implausible
    # exclusion rate must stop the run rather than purge production rows.
    if records and excluded/len(records) > 0.10:
        raise RuntimeError(f"{label}: excluding {excluded}/{len(records)} as is_test -- refusing.")
    if STRICT and unstamped:
        raise RuntimeError(f"{label}: {unstamped} record(s) have no explicit is_test value.")
    return kept

print("Reading SOURCE Attio custom objects...")
organizations=prod_only(pages("/objects/organizations/records/query"),"organizations")
people=prod_only(pages("/objects/person/records/query"),"person")
deals=prod_only(pages("/objects/deal/records/query"),"deals")
buyer_entries=prod_only(pages("/lists/buyer_role/entries/query"),"buyer_roles")
seller_entries=prod_only(pages("/lists/seller_role/entries/query"),"seller_roles")

# /workspace_members is a core workspace endpoint, not a custom object --
# available on SOURCE the same as anywhere else. Populates `users` and
# owner_attio_id on organizations/person/deals.
try: members=request("GET","/workspace_members").get("data",[])
except Exception as exc:
    print(f"WARNING: workspace members unavailable: {exc}"); members=[]

counts={"users":len(members),"organizations":len(organizations),"person":len(people),"deals":len(deals),"buyer_roles":len(buyer_entries),"seller_roles":len(seller_entries)}
for name,count in counts.items(): print(f"{name:16} {count}")
if not APPLY:
    print("DRY RUN complete. Add -Apply to upsert into PostgreSQL.")
    sys.exit(0)

import psycopg
from psycopg.types.json import Jsonb
def J(value): return None if value is None else Jsonb(value)

with psycopg.connect(os.environ["WUSOOL_DATABASE_URL"], connect_timeout=10) as conn:
  with conn.cursor() as c:
    c.execute("SELECT current_database()")
    if c.fetchone()[0] != "wusool_crm": raise RuntimeError("Refusing sync outside wusool_crm")

    user_rows=[]
    for m in members:
      mid=str((m.get("id") or {}).get("workspace_member_id") or m.get("workspace_member_id") or m.get("id") or "")
      if not mid:continue
      name=m.get("name") or " ".join(x for x in (m.get("first_name"),m.get("last_name")) if x) or m.get("email_address") or mid
      user_rows.append((mid,name,m.get("email_address"),m.get("access_level"),not bool(m.get("is_suspended")),J(m)))
    c.executemany("""INSERT INTO users(attio_id,name,email,access,active,raw_attio) VALUES(%s,%s,%s,%s,%s,%s)
      ON CONFLICT(attio_id) DO UPDATE SET name=excluded.name,email=excluded.email,access=excluded.access,active=excluded.active,raw_attio=excluded.raw_attio,updated_at=now()""",user_rows)
    user_ids={r[0] for r in user_rows}

    org_rows=[]
    for r in organizations:
      v=vals(r); rid=record_id(r)
      org_rows.append((rid,first(v,"name") or f"Unnamed SOURCE Organization [{rid}]",first(v,"description"),titles(v,"type"),first(v,"client_type"),titles(v,"sector_focus"),titles(v,"stage_focus"),titles(v,"geographic_focus"),first(v,"hq_country"),first(v,"region"),domains(v),titles(v,"categories"),first(v,"relationship_status"),first(v,"connection_strength"),actor(v,"owner") if actor(v,"owner") in user_ids else None,first(v,"last_interaction_at"),J(money(v,"funding_raised")),first(v,"estimated_arr"),first(v,"angellist"),first(v,"facebook"),first(v,"instagram"),first(v,"twitter"),integer(v,"twitter_follower_count"),first(v,"foundation_date"),first(v,"ticket_size"),first(v,"lead_source"),first(v,"lead_source_detail"),first(v,"employee_range"),first(v,"linkedin"),first(v,"logo_url"),boolean(v,"is_active"),J(r)))
    c.executemany("""INSERT INTO organizations(attio_id,name,description,type,client_type,sector_focus,stage_focus,geographic_focus,hq_country,region,domains,categories,relationship_status,connection_strength,owner_attio_id,last_interaction_at,funding_raised,estimated_arr,angellist,facebook,instagram,twitter,twitter_follower_count,foundation_date,ticket_size,lead_source,lead_source_detail,employee_range,linkedin,logo_url,is_active,raw_attio)
      VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
      ON CONFLICT(attio_id) DO UPDATE SET name=excluded.name,description=excluded.description,type=excluded.type,client_type=excluded.client_type,sector_focus=excluded.sector_focus,stage_focus=excluded.stage_focus,geographic_focus=excluded.geographic_focus,hq_country=excluded.hq_country,region=excluded.region,domains=excluded.domains,categories=excluded.categories,relationship_status=excluded.relationship_status,connection_strength=excluded.connection_strength,owner_attio_id=excluded.owner_attio_id,last_interaction_at=excluded.last_interaction_at,funding_raised=excluded.funding_raised,estimated_arr=excluded.estimated_arr,angellist=excluded.angellist,facebook=excluded.facebook,instagram=excluded.instagram,twitter=excluded.twitter,twitter_follower_count=excluded.twitter_follower_count,foundation_date=excluded.foundation_date,ticket_size=excluded.ticket_size,lead_source=excluded.lead_source,lead_source_detail=excluded.lead_source_detail,employee_range=excluded.employee_range,linkedin=excluded.linkedin,logo_url=excluded.logo_url,is_active=excluded.is_active,raw_attio=excluded.raw_attio,updated_at=now()""",org_rows)
    org_ids={r[0] for r in org_rows}
    org_ids_list=list(org_ids)
    if not org_ids_list: raise RuntimeError("SOURCE returned zero organizations; refusing to mark all organizations removed.")
    c.execute("UPDATE organizations SET removed_at=now() WHERE removed_at IS NULL AND NOT (attio_id = ANY(%s))",(org_ids_list,))
    c.execute("UPDATE organizations SET removed_at=NULL WHERE removed_at IS NOT NULL AND attio_id = ANY(%s)",(org_ids_list,))

    person_rows=[]
    for r in people:
      v=vals(r); rid=record_id(r); company=ref(v,"company")
      person_rows.append((rid,first(v,"name") or f"Unnamed SOURCE Person [{rid}]",", ".join(titles(v,"role")) or None,company if company in org_ids else None,emails(v),first(v,"linkedin"),first(v,"relationship_status"),first(v,"connection_strength"),actor(v,"owner") if actor(v,"owner") in user_ids else None,first(v,"last_interaction_at"),first(v,"job_title"),first(v,"contact_type"),first(v,"phone"),first(v,"avatar_url"),first(v,"angellist"),first(v,"facebook"),first(v,"instagram"),first(v,"twitter"),integer(v,"twitter_follower_count"),J(r)))
    c.executemany("""INSERT INTO person(attio_id,name,role,company_attio_id,email,linkedin,relationship_status,connection_strength,owner_attio_id,last_interaction_at,job_title,contact_type,phone,avatar_url,angellist,facebook,instagram,twitter,twitter_follower_count,raw_attio)
      VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
      ON CONFLICT(attio_id) DO UPDATE SET name=excluded.name,role=excluded.role,company_attio_id=excluded.company_attio_id,email=excluded.email,linkedin=excluded.linkedin,relationship_status=excluded.relationship_status,connection_strength=excluded.connection_strength,owner_attio_id=excluded.owner_attio_id,last_interaction_at=excluded.last_interaction_at,job_title=excluded.job_title,contact_type=excluded.contact_type,phone=excluded.phone,avatar_url=excluded.avatar_url,angellist=excluded.angellist,facebook=excluded.facebook,instagram=excluded.instagram,twitter=excluded.twitter,twitter_follower_count=excluded.twitter_follower_count,raw_attio=excluded.raw_attio,updated_at=now()""",person_rows)
    person_ids={r[0] for r in person_rows}
    person_ids_list=list(person_ids)
    if not person_ids_list: raise RuntimeError("SOURCE returned zero people; refusing to mark all people removed.")
    c.execute("UPDATE person SET removed_at=now() WHERE removed_at IS NULL AND NOT (attio_id = ANY(%s))",(person_ids_list,))
    c.execute("UPDATE person SET removed_at=NULL WHERE removed_at IS NOT NULL AND attio_id = ANY(%s)",(person_ids_list,))

    deal_rows=[]
    for r in deals:
      v=vals(r); rid=record_id(r); buyer=ref(v,"buyer_id"); seller=ref(v,"seller_id")
      deal_rows.append((rid,first(v,"deal_name") or f"Unnamed SOURCE Deal [{rid}]",first(v,"deal_stage"),first(v,"stage_changed_at"),first(v,"deal_status"),buyer if buyer in org_ids else None,buyer if buyer in person_ids else None,seller if seller in org_ids else None,actor(v,"deal_owner") if actor(v,"deal_owner") in user_ids else None,J(money(v,"deal_value")),first(v,"teaser_status"),int(number(v,"nda_count") or 0),boolean(v,"cim_ready"),boolean(v,"deal_memo_ready"),first(v,"contract_signed_date"),first(v,"exclusivity_date"),first(v,"data_room_substatus"),first(v,"nda_status"),number(v,"estimated_deal_value_usd"),first(v,"expected_close_date"),number(v,"fee"),titles(v,"assigned_advisor"),first(v,"deal_type"),boolean(v,"universe_constructed"),integer(v,"universe_size"),boolean(v,"shortlist_approved"),integer(v,"shortlist_size"),integer(v,"tier1_contacted"),integer(v,"responses"),integer(v,"counterparty_interested"),first(v,"start_date"),first(v,"expiry_date"),J(money(v,"retainer_amount")),first(v,"source_mandate_entry_id"),J(r)))
    c.executemany("""INSERT INTO deals(attio_id,name,stage,stage_changed_at,deal_status,buyer_organization_attio_id,buyer_person_attio_id,seller_organization_attio_id,owner_attio_id,value,teaser_status,nda_count,cim_ready,deal_memo_ready,contract_signed_date,exclusivity_date,data_room_substatus,nda_status,estimated_deal_value_usd,expected_close_date,fee,assigned_advisor,deal_type,universe_constructed,universe_size,shortlist_approved,shortlist_size,tier1_contacted,responses,counterparty_interested,mandate_start_date,mandate_expiry_date,retainer_amount,source_mandate_entry_id,raw_attio)
      VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,COALESCE(%s,false),%s,COALESCE(%s,false),%s,%s,%s,%s,%s,%s,%s,%s,%s)
      ON CONFLICT(attio_id) DO UPDATE SET name=excluded.name,stage=excluded.stage,stage_changed_at=excluded.stage_changed_at,deal_status=excluded.deal_status,buyer_organization_attio_id=excluded.buyer_organization_attio_id,buyer_person_attio_id=excluded.buyer_person_attio_id,seller_organization_attio_id=excluded.seller_organization_attio_id,owner_attio_id=excluded.owner_attio_id,value=excluded.value,teaser_status=excluded.teaser_status,nda_count=excluded.nda_count,cim_ready=excluded.cim_ready,deal_memo_ready=excluded.deal_memo_ready,contract_signed_date=excluded.contract_signed_date,exclusivity_date=excluded.exclusivity_date,data_room_substatus=excluded.data_room_substatus,nda_status=excluded.nda_status,estimated_deal_value_usd=excluded.estimated_deal_value_usd,expected_close_date=excluded.expected_close_date,fee=excluded.fee,assigned_advisor=excluded.assigned_advisor,deal_type=excluded.deal_type,universe_constructed=excluded.universe_constructed,universe_size=excluded.universe_size,shortlist_approved=excluded.shortlist_approved,shortlist_size=excluded.shortlist_size,tier1_contacted=excluded.tier1_contacted,responses=excluded.responses,counterparty_interested=excluded.counterparty_interested,mandate_start_date=excluded.mandate_start_date,mandate_expiry_date=excluded.mandate_expiry_date,retainer_amount=excluded.retainer_amount,source_mandate_entry_id=excluded.source_mandate_entry_id,raw_attio=excluded.raw_attio,updated_at=now()""",deal_rows)
    deal_ids_list=[r[0] for r in deal_rows]
    if not deal_ids_list: raise RuntimeError("SOURCE returned zero deals; refusing to delete all deals.")
    c.execute("DELETE FROM deals WHERE NOT (attio_id = ANY(%s))",(deal_ids_list,))

    buyer_rows=[]
    for e in buyer_entries:
      v=vals(e); org=parent_id(e); contact=ref(v,"key_contact")
      buyer_rows.append((org,first(v,"model"),first(v,"mandate_status"),J(money(v,"ebitda_floor")),J(money(v,"check_size_min")),J(money(v,"check_size_max")),J(money(v,"ev_ceiling")),first(v,"deal_structure_tolerance"),boolean(v,"earnout_tolerance"),boolean(v,"profitable_only"),first(v,"investment_strategy"),first(v,"notes"),contact if contact in person_ids else None,first(v,"acquisition_enrichment"),integer(v,"deals_introduced"),integer(v,"deals_converted"),J(money(v,"ebitda_ceiling")),J(money(v,"estimated_aum")),first(v,"notable_investments"),first(v,"key_personnel"),first(v,"relationship_warmth"),titles(v,"target_region"),titles(v,"target_country"),first(v,"last_mandate_briefing_date"),first(v,"prior_gcc_acquisition"),boolean(v,"is_active"),entry_id(e),J(e)))
    c.executemany("""INSERT INTO buyer_roles(org_attio_id,model,mandate_status,ebitda_floor,check_size_min,check_size_max,ev_ceiling,deal_structure_tolerance,earnout_tolerance,profitable_only,investment_strategy,notes,key_contact_attio_id,acquisition_enrichment,deals_introduced,deals_converted,ebitda_ceiling,estimated_aum,notable_investments,key_personnel,relationship_warmth,target_region,target_country,last_mandate_briefing_date,prior_gcc_acquisition,is_active,legacy_entry_id,raw_attio)
      VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
      ON CONFLICT(legacy_entry_id) DO UPDATE SET org_attio_id=excluded.org_attio_id,model=excluded.model,mandate_status=excluded.mandate_status,ebitda_floor=excluded.ebitda_floor,check_size_min=excluded.check_size_min,check_size_max=excluded.check_size_max,ev_ceiling=excluded.ev_ceiling,deal_structure_tolerance=excluded.deal_structure_tolerance,earnout_tolerance=excluded.earnout_tolerance,profitable_only=excluded.profitable_only,investment_strategy=excluded.investment_strategy,notes=excluded.notes,key_contact_attio_id=excluded.key_contact_attio_id,acquisition_enrichment=excluded.acquisition_enrichment,deals_introduced=excluded.deals_introduced,deals_converted=excluded.deals_converted,ebitda_ceiling=excluded.ebitda_ceiling,estimated_aum=excluded.estimated_aum,notable_investments=excluded.notable_investments,key_personnel=excluded.key_personnel,relationship_warmth=excluded.relationship_warmth,target_region=excluded.target_region,target_country=excluded.target_country,last_mandate_briefing_date=excluded.last_mandate_briefing_date,prior_gcc_acquisition=excluded.prior_gcc_acquisition,is_active=excluded.is_active,raw_attio=excluded.raw_attio,updated_at=now()""",buyer_rows)
    buyer_entry_ids_list=[r[-2] for r in buyer_rows]
    if not buyer_entry_ids_list: raise RuntimeError("SOURCE returned zero buyer_role entries; refusing to delete all buyer_roles.")
    c.execute("DELETE FROM buyer_roles WHERE NOT (legacy_entry_id = ANY(%s))",(buyer_entry_ids_list,))

    seller_rows=[]
    for e in seller_entries:
      v=vals(e); org=parent_id(e)
      seller_rows.append((org,first(v,"outreach_tier"),first(v,"appetite_signal"),first(v,"relationship_status"),J(money(v,"est_revenue")),J(money(v,"est_ebitda")),J(money(v,"owner_salary")),J(money(v,"valuation_low")),J(money(v,"valuation_mid")),J(money(v,"valuation_high")),first(v,"sell_timeline"),number(v,"readiness_score"),first(v,"readiness_band"),first(v,"last_attempt_date"),first(v,"last_attempt_channel"),first(v,"last_attempt_outcome"),number(v,"lead_quality_score"),first(v,"re_engage_date"),boolean(v,"is_active"),integer(v,"years_active"),first(v,"funding_stage"),J(money(v,"revenue_last_full_year")),J(money(v,"revenue_year_before")),number(v,"gross_margin_pct"),boolean(v,"ebitda_deducts_salary"),J(money(v,"annual_rent_cost")),number(v,"largest_customer_revenue_pct"),number(v,"repeat_revenue_pct"),integer(v,"location_count"),number(v,"benchmark_score"),first(v,"benchmark_band"),first(v,"benchmark_quartile"),number(v,"pct_ebitda_margin"),number(v,"pct_revenue_growth"),number(v,"pct_revenue_per_employee"),number(v,"pct_concentration"),number(v,"pct_gross_margin"),number(v,"pct_premises_cost"),number(v,"pct_recurring_revenue"),number(v,"pct_capital_efficiency"),number(v,"pct_revenue_scale"),J(money(v,"implied_ev_low")),J(money(v,"implied_ev_high")),J(money(v,"ebitda_adjusted")),integer(v,"headcount"),integer(v,"days_to_get_paid"),boolean(v,"data_consent"),first(v,"lead_priority"),first(v,"routing_reason"),first(v,"quality_check"),first(v,"benchmark_review"),boolean(v,"include_in_benchmark"),first(v,"review_note"),first(v,"headline_flag"),first(v,"recommended_referral"),entry_id(e),J(e)))
    c.executemany("""INSERT INTO seller_roles(org_attio_id,outreach_tier,appetite_signal,relationship_status,est_revenue,est_ebitda,owner_salary,valuation_low,valuation_mid,valuation_high,sell_timeline,readiness_score,readiness_band,last_attempt_date,last_attempt_channel,last_attempt_outcome,lead_quality_score,re_engage_date,is_active,years_active,funding_stage,revenue_last_full_year,revenue_year_before,gross_margin_pct,ebitda_deducts_salary,annual_rent_cost,largest_customer_revenue_pct,repeat_revenue_pct,location_count,benchmark_score,benchmark_band,benchmark_quartile,pct_ebitda_margin,pct_revenue_growth,pct_revenue_per_employee,pct_concentration,pct_gross_margin,pct_premises_cost,pct_recurring_revenue,pct_capital_efficiency,pct_revenue_scale,implied_ev_low,implied_ev_high,ebitda_adjusted,headcount,days_to_get_paid,data_consent,lead_priority,routing_reason,quality_check,benchmark_review,include_in_benchmark,review_note,headline_flag,recommended_referral,legacy_entry_id,raw_attio)
      VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
      ON CONFLICT(legacy_entry_id) DO UPDATE SET org_attio_id=excluded.org_attio_id,outreach_tier=excluded.outreach_tier,appetite_signal=excluded.appetite_signal,relationship_status=excluded.relationship_status,est_revenue=excluded.est_revenue,est_ebitda=excluded.est_ebitda,owner_salary=excluded.owner_salary,valuation_low=excluded.valuation_low,valuation_mid=excluded.valuation_mid,valuation_high=excluded.valuation_high,sell_timeline=excluded.sell_timeline,readiness_score=excluded.readiness_score,readiness_band=excluded.readiness_band,last_attempt_date=excluded.last_attempt_date,last_attempt_channel=excluded.last_attempt_channel,last_attempt_outcome=excluded.last_attempt_outcome,lead_quality_score=excluded.lead_quality_score,re_engage_date=excluded.re_engage_date,is_active=excluded.is_active,years_active=excluded.years_active,funding_stage=excluded.funding_stage,revenue_last_full_year=excluded.revenue_last_full_year,revenue_year_before=excluded.revenue_year_before,gross_margin_pct=excluded.gross_margin_pct,ebitda_deducts_salary=excluded.ebitda_deducts_salary,annual_rent_cost=excluded.annual_rent_cost,largest_customer_revenue_pct=excluded.largest_customer_revenue_pct,repeat_revenue_pct=excluded.repeat_revenue_pct,location_count=excluded.location_count,benchmark_score=excluded.benchmark_score,benchmark_band=excluded.benchmark_band,benchmark_quartile=excluded.benchmark_quartile,pct_ebitda_margin=excluded.pct_ebitda_margin,pct_revenue_growth=excluded.pct_revenue_growth,pct_revenue_per_employee=excluded.pct_revenue_per_employee,pct_concentration=excluded.pct_concentration,pct_gross_margin=excluded.pct_gross_margin,pct_premises_cost=excluded.pct_premises_cost,pct_recurring_revenue=excluded.pct_recurring_revenue,pct_capital_efficiency=excluded.pct_capital_efficiency,pct_revenue_scale=excluded.pct_revenue_scale,implied_ev_low=excluded.implied_ev_low,implied_ev_high=excluded.implied_ev_high,ebitda_adjusted=excluded.ebitda_adjusted,headcount=excluded.headcount,days_to_get_paid=excluded.days_to_get_paid,data_consent=excluded.data_consent,lead_priority=excluded.lead_priority,routing_reason=excluded.routing_reason,quality_check=excluded.quality_check,benchmark_review=excluded.benchmark_review,include_in_benchmark=excluded.include_in_benchmark,review_note=excluded.review_note,headline_flag=excluded.headline_flag,recommended_referral=excluded.recommended_referral,raw_attio=excluded.raw_attio,updated_at=now()""",seller_rows)
    seller_entry_ids_list=[r[-2] for r in seller_rows]
    if not seller_entry_ids_list: raise RuntimeError("SOURCE returned zero seller_role entries; refusing to delete all seller_roles.")
    c.execute("DELETE FROM seller_roles WHERE NOT (legacy_entry_id = ANY(%s))",(seller_entry_ids_list,))
  with conn.cursor() as check:
    for table, expected in counts.items():
      query = f"SELECT count(*) FROM {table} WHERE removed_at IS NULL" if table in ("organizations","person") else f"SELECT count(*) FROM {table}"
      check.execute(query)
      actual=check.fetchone()[0]
      print(f"validated {table:16} expected={expected} actual={actual}")
      if actual != expected:
        raise RuntimeError(f"Count mismatch for {table}: expected {expected}, found {actual}")
  conn.commit()
print("PostgreSQL sync committed successfully.")
'@ | py -
if ($LASTEXITCODE -ne 0) { throw "SOURCE Attio to PostgreSQL sync failed with exit code $LASTEXITCODE." }
} finally {
  Remove-Item Env:\WUSOOL_SOURCE_ATTIO_API_KEY -ErrorAction SilentlyContinue
  Remove-Item Env:\WUSOOL_DATABASE_URL -ErrorAction SilentlyContinue
  Remove-Item Env:\WUSOOL_SYNC_APPLY -ErrorAction SilentlyContinue
  Remove-Item Env:\WUSOOL_STRICT_IS_TEST -ErrorAction SilentlyContinue
}
