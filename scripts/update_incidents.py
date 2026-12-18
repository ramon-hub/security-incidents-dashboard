"""Pull security-news RSS feeds, keep cyber incident stories, merge duplicates and tag them.

Writes data/incidents.json and embeds a snapshot in incidents.html (so the page also
works when opened as a local file). Standard library only.

Usage:
  python scripts/update_incidents.py                      # fetch the live feeds
  python scripts/update_incidents.py --file a.xml b.xml   # test with saved feeds
"""
import argparse
import datetime as dt
import email.utils
import hashlib
import html
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "incidents.json"
PAGE = ROOT / "incidents.html"

DEFAULT_SOURCES = [
    {"name": "BleepingComputer", "url": "https://www.bleepingcomputer.com/feed/"},
    {"name": "The Record", "url": "https://therecord.media/feed"},
    {"name": "SecurityWeek", "url": "https://www.securityweek.com/feed/"},
    {"name": "The Hacker News", "url": "https://feeds.feedburner.com/TheHackersNews"},
    {"name": "Security.nl", "url": "https://www.security.nl/rss/headlines.xml"},
]
DEFAULT_KEEP_DAYS = 120
UA = "Mozilla/5.0 (compatible; ghas-hub-incidents/1.0; +https://github.com)"

# ---------- classification ----------------------------------------------------

def rx(*words):
    return re.compile(r"\b(?:" + "|".join(words) + r")", re.I)

TYPES = {
    "Ransomware": re.compile(
        r"\bransomware\b.*\b(attack|hit|claim|strik|victim|gang|incident|aanval|getroffen|slachtoffer|encrypt|extort)"
        r"|\b(attack|hit|claim|strik|victim|gang|getroffen|slachtoffer)\w*\b.*\bransomware\b", re.I),
    "Data breach": rx(r"breach", r"data ?leak", r"leaked", r"datalek", r"gelekt", r"stolen", r"gestolen",
                      r"steal", r"theft", r"exfiltrat", r"exposed", r"exposes", r"unauthori[sz]ed access",
                      r"onbevoegde toegang", r"diefstal"),
    "Cyberattack": rx(r"cyber[- ]?attack", r"cyberaanval", r"hacked", r"gehackt", r"hack\b", r"intrusion",
                      r"compromised", r"gecompromitteerd", r"security incident", r"cybersecurity incident",
                      r"beveiligingsincident", r"cyber incident"),
    "DDoS": rx(r"ddos"),
    "Supply chain": rx(r"supply[- ]chain attack", r"hijacked", r"trojani[sz]ed", r"malicious (?:package|update|version|installer)",
                       r"malware found in official", r"backdoored", r"gekaapt"),
}
# Headlines that look like incidents but are research, opinion or vendor news.
EXCLUDE = re.compile(
    r"\b(how to|how |why |what |webinar|podcast|in other news|week in review|weekly|recap|roundup|"
    r"best practices|guide|survey|report finds|study|funding|raises \$|acquires|acquisition|"
    r"can be|could|would|should|might|tips|explained|patch tuesday|sponsored|interview)\b|\?$", re.I)

SECTORS = {
    "Healthcare": rx(r"health", r"hospital", r"ziekenhuis", r"clinic", r"medical", r"pharma", r"patient", r"zorg"),
    "Financial services": rx(r"bank", r"financ", r"fintech", r"insur", r"verzeker", r"investment", r"retirement",
                             r"pension", r"crypto exchange", r"payment", r"broker", r"credit"),
    "Public sector": rx(r"government", r"ministry", r"ministerie", r"gemeente", r"municipal", r"council",
                        r"agency", r"department", r"federal", r"state ", r"police", r"politie", r"overheid", r"city of"),
    "Education": rx(r"school", r"universit", r"college", r"student", r"onderwijs"),
    "Retail": rx(r"retail", r"store", r"supermarket", r"supermarkt", r"e-commerce", r"webshop", r"fashion", r"brand"),
    "Transport & logistics": rx(r"airline", r"airport", r"luchthaven", r"rail", r"logistic", r"shipping", r"port\b",
                                r"haven", r"transport", r"ryanair", r"freight", r"courier"),
    "Energy & utilities": rx(r"energy", r"energie", r"utility", r"utilities", r"\boil\b", r"\bgas\b", r"water",
                             r"power", r"grid", r"nuclear"),
    "Telecom": rx(r"telecom", r"telco", r"mobile operator", r"carrier", r"isp\b", r"provider"),
    "Manufacturing": rx(r"manufactur", r"automotive", r"car ?maker", r"factory", r"fabrikant", r"industrial", r"steel"),
    "Technology": rx(r"software", r"saas", r"cloud", r"github", r"microsoft", r"tech", r"\bit firm", r"developer",
                     r"open[- ]source", r"npm", r"pypi"),
    "Gaming & media": rx(r"gaming", r"game", r"online\b.*players", r"players", r"media", r"broadcaster", r"streaming"),
}

COUNTRIES = [  # (code, group, patterns)
    ("NL", "Europe", r"netherlands|dutch|nederland|nederlandse|amsterdam|rotterdam"),
    ("BE", "Europe", r"belgium|belgian|belgi[eë]|belgische"),
    ("DE", "Europe", r"germany|german|duitsland|duitse"),
    ("UK", "Europe", r"\buk\b|united kingdom|british|britain|england|scotland|wales|london|\bbrits|\bnhs\b|\bbritse"),
    ("FR", "Europe", r"france|french|frankrijk|\bfrans\b|\bfranse\b|paris"),
    ("ES", "Europe", r"spain|spanish|spanje"),
    ("IT", "Europe", r"italy|italian|itali[eë]"),
    ("SE", "Europe", r"sweden|swedish|zweden|zweedse"),
    ("NO", "Europe", r"norway|norwegian|noorwegen|noorse"),
    ("DK", "Europe", r"denmark|danish|denemarken|deense"),
    ("FI", "Europe", r"finland|finnish|finse|\bfins\b"),
    ("CH", "Europe", r"switzerland|swiss|zwitserland"),
    ("AT", "Europe", r"austria|austrian|oostenrijk"),
    ("PL", "Europe", r"poland|polish|polen"),
    ("IE", "Europe", r"ireland|irish|ierland"),
    ("RO", "Europe", r"romania|romanian|roemeni"),
    ("EU", "Europe", r"\beu\b|europe|european|europese"),
    ("US", "North America", r"\bus\b|u\.s\.|united states|american|amerikaans|federal|state of|cisa|fbi|\bsec\b|8-k|county|school district|medicaid|social security administration|\bhhs\b|"
           r"\b(alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia state|hawaii|idaho|illinois|indiana|iowa|kansas|"
           r"kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|"
           r"new jersey|new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|"
           r"south dakota|tennessee|texas|utah|vermont|virginia|washington state|west virginia|wisconsin|wyoming)\b"),
    ("CA", "North America", r"canada|canadian"),
    ("AE", "Middle East & Africa", r"\buae\b|emirates|dubai|abu dhabi"),
    ("SA", "Middle East & Africa", r"saudi"),
    ("IL", "Middle East & Africa", r"israel"),
    ("ZA", "Middle East & Africa", r"south africa"),
    ("AU", "Asia-Pacific", r"australia|australian"),
    ("JP", "Asia-Pacific", r"japan|japanese"),
    ("IN", "Asia-Pacific", r"\bindia\b|indian"),
    ("CN", "Asia-Pacific", r"china|chinese"),
    ("KR", "Asia-Pacific", r"korea"),
    ("SG", "Asia-Pacific", r"singapore"),
]
COUNTRIES = [(c, g, re.compile(r"(?:" + p + r")", re.I)) for c, g, p in COUNTRIES]

# ---------- organisation extraction ------------------------------------------

VERBS = (r"says|said|confirms|confirmed|discloses|disclosed|reports|reported|warns|notifies|notifying|"
         r"investigating|investigates|suffers|suffered|hit by|struck by|targeted by|recovering|restores|restoring|"
         r"shuts|takes .{0,15} offline|data breach|breach|breached|cyberattack|cyber attack|ransomware attack|"
         r"ransomware|hack|was hacked|hacked|attack|outage|"
         r"meldt|waarschuwt|getroffen|slachtoffer|lekt|onderzoekt|bevestigt|gehackt|datalek|cyberaanval")
CAP = r"[A-Z0-9][\w&.'’-]*"
ORG_LEAD = re.compile(r"^(?P<org>" + CAP + r"(?:\s+" + CAP + r"){0,4}?)(?:['’]s)?\s+(?i:" + VERBS + r")\b")
ORG_AFTER = re.compile(
    r"(?i:attack|breach|hack|incident|leak|ransomware|datalek|aanval)\s+"
    r"(?i:on|at|of|against|hits|bij|op|treft|raakt)\s+(?:(?:the|de|het|[a-z][\w-]*)\s+){0,3}"
    r"(?P<org>" + CAP + r"(?:\s+" + CAP + r"){0,3})")
ORG_DUTCH_LEAD = re.compile(r"^(?i:datalek|hack|cyberaanval|ransomware-aanval|ddos-aanval)\s+(?i:bij\s+)?(?P<org>"
                            + CAP + r"(?:\s+" + CAP + r"){0,3})")
NOT_ORG = re.compile(
    r"^(hackers?|attackers?|researchers?|threat actors?|new|the|a|an|ransomware|cyberattack|cyber|data|"
    r"millions?|thousands?|hundreds?|over|nearly|more|us|uk|eu|why|how|what|report|police|gang|group|"
    r"malware|microsoft patches|ai|in|on|after|de|het|een|nieuwe|ook|dutch|german|british|french|us|american|"
    r"european|chinese|russian|iranian|north korean)$", re.I)
TITLE_WORDS = re.compile(r"\b(Says|Confirms|Discloses|Reports|Warns|Data|Breach|Hit|Hackers?)\b")


def find_org(title):
    # "X ransomware claims attack on Y": X is the gang, Y the victim.
    order = (ORG_AFTER,) if re.search(r"\bclaim", title, re.I) else (ORG_DUTCH_LEAD, ORG_LEAD, ORG_AFTER)
    for pat in order:
        m = pat.search(title)
        if not m:
            continue
        org = m.group("org").strip(" -:,'’")
        # Title Case headlines: cut at the first verb-like word that slipped in.
        org = TITLE_WORDS.split(org)[0].strip(" -:,'’")
        words = org.split()
        while words and NOT_ORG.match(words[0]):
            words = words[1:]
        org = " ".join(words)
        if 2 <= len(org) <= 40 and len(words) <= 5 and not NOT_ORG.match(org):
            return org
    return ""

# ---------- feed parsing ------------------------------------------------------

def text(el, *names):
    for n in names:
        found = el.find(n)
        if found is not None:
            if found.text and found.text.strip():
                return found.text.strip()
            if found.get("href"):
                return found.get("href").strip()
    return ""


def parse_date(value):
    if not value:
        return None
    try:
        d = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            d = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(dt.timezone.utc)


def strip_tags(s):
    return html.unescape(re.sub(r"<[^>]+>", " ", s or "")).strip()


def parse_feed(xml_bytes, source):
    root = ET.fromstring(xml_bytes)
    atom = "{http://www.w3.org/2005/Atom}"
    entries = root.findall("./channel/item") or root.findall(f"{atom}entry")
    out = []
    for e in entries:
        title = strip_tags(text(e, "title", f"{atom}title"))
        link = text(e, "link", f"{atom}link")
        date = parse_date(text(e, "pubDate", f"{atom}published", f"{atom}updated",
                               "{http://purl.org/dc/elements/1.1/}date"))
        desc = strip_tags(text(e, "description", f"{atom}summary"))[:400]
        cats = " ".join(c.text or "" for c in e.findall("category"))
        if title and link.startswith(("https://", "http://")):
            out.append({"title": title, "url": link, "date": date, "desc": desc, "cats": cats, "source": source})
    return out


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.5"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read()

# ---------- incident building -------------------------------------------------

def find_regions(text):
    regions = []
    for code, group, pat in COUNTRIES:
        if pat.search(text) and code not in [r["code"] for r in regions]:
            regions.append({"code": code, "group": group})
    return regions[:3]


def classify(entry):
    title = entry["title"]
    if EXCLUDE.search(title):
        return None
    types = [name for name, pat in TYPES.items() if pat.search(title)]
    if not types:
        return None
    blob = f"{title} {entry['desc']} {entry['cats']}"
    org = find_org(title)
    sectors = [name for name, pat in SECTORS.items() if pat.search(blob)][:2]
    regions = find_regions(f"{title} {entry['desc']}")
    return {
        "id": hashlib.sha1(entry["url"].encode()).hexdigest()[:12],
        "date": entry["date"].isoformat(timespec="minutes"),
        "title": title,
        "url": entry["url"],
        "org": org,
        "types": types,
        "sectors": sectors,
        "regions": regions,
        "sources": [{"name": entry["source"], "url": entry["url"], "title": title}],
    }


STOP = set("a an the of on in at to for and or by with from after over its is are was were has have new "
           "de het een van op in bij voor en of met na naar door is zijn".split())


def tokens(title):
    return {w for w in re.findall(r"[a-z0-9]+", title.lower()) if w not in STOP and len(w) > 2}


def same_story(a, b):
    da, db = dt.datetime.fromisoformat(a["date"]), dt.datetime.fromisoformat(b["date"])
    if abs((da - db).days) > 5:
        return False
    if a["org"] and a["org"].lower() == b["org"].lower():
        return True
    ta, tb = tokens(a["title"]), tokens(b["title"])
    return bool(ta and tb) and len(ta & tb) / len(ta | tb) >= 0.5


def merge(into, other):
    have = {s["url"] for s in into["sources"]}
    for s in other["sources"]:
        if s["url"] not in have:
            into["sources"].append(s)
    if other["date"] < into["date"]:
        into["date"] = other["date"]
    into["org"] = into["org"] or other["org"]
    for key in ("types", "sectors"):
        into[key] = list(dict.fromkeys(into[key] + other[key]))
    codes = {r["code"] for r in into["regions"]}
    into["regions"] += [r for r in other["regions"] if r["code"] not in codes]


def embed_snapshot(data):
    if not PAGE.exists():
        return
    page = PAGE.read_text(encoding="utf-8")
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    new = re.sub(r'(<script id="seed-incidents" type="application/json">)(.*?)(</script>)',
                 lambda m: m.group(1) + blob + m.group(3), page, count=1, flags=re.S)
    if new != page:
        PAGE.write_text(new, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", nargs="*", help="saved feed files to use instead of fetching")
    args = ap.parse_args()

    current = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    sources = current.get("sources") or DEFAULT_SOURCES
    keep_days = int(current.get("keep_days", DEFAULT_KEEP_DAYS))
    items = current.get("items", [])
    now = dt.datetime.now(dt.timezone.utc)

    entries, failed = [], []
    if args.file:
        for i, path in enumerate(args.file):
            entries += parse_feed(Path(path).read_bytes(), sources[i % len(sources)]["name"])
    else:
        for s in sources:
            try:
                got = parse_feed(fetch(s["url"]), s["name"])
                entries += got
                print(f"  {s['name']}: {len(got)} items")
            except Exception as exc:  # one broken feed must not stop the others
                failed.append(s["name"])
                print(f"  {s['name']}: FAILED ({exc.__class__.__name__}: {exc})", file=sys.stderr)

    cutoff = now - dt.timedelta(days=keep_days)
    known_urls = {src["url"] for it in items for src in it["sources"]}
    found = new = 0
    for e in entries:
        if e["date"] is None:
            e["date"] = now
        if e["date"] < cutoff or e["url"] in known_urls:
            continue
        inc = classify(e)
        if not inc:
            continue
        found += 1
        known_urls.add(e["url"])
        twin = next((it for it in items if same_story(it, inc)), None)
        if twin:
            merge(twin, inc)
        else:
            items.append(inc)
            new += 1

    items = [it for it in items if dt.datetime.fromisoformat(it["date"]) >= cutoff]
    for it in items:  # re-tag stored incidents that still have no country, using every source headline
        if not it.get("regions"):
            it["regions"] = find_regions(" ".join([it["title"]] + [s.get("title", "") for s in it.get("sources", [])]))
    items.sort(key=lambda it: it["date"], reverse=True)
    data = {
        "updated": now.isoformat(timespec="minutes") if new or found or not OUT.exists() else current.get("updated"),
        "keep_days": keep_days,
        "sources": sources,
        "failed_sources": failed,
        "items": items,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    embed_snapshot(data)
    print(f"{len(entries)} feed items, {found} incident stories, {new} new incidents, {len(items)} kept"
          + (f", failed: {', '.join(failed)}" if failed else ""))


if __name__ == "__main__":
    main()
