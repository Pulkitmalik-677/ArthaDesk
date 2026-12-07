"""Conservative issuer aliases for the Nifty 50 companies, the two NIFTY indices and a few earlier additions.

Not a complete exchange instrument master. Every alias is an application-owned string; a headline is never used to create
one. Look-alikes (a surname, a subsidiary, a common noun, a different bank) are rejected by ``ALIAS_GUARDS``, and an alias
that cannot be made safe is left out so the story abstains instead of linking wrongly."""
from functools import lru_cache
import re

LINK_POLICY = 'curated_alias_context_v3'

_OTHER_RELIANCE_ENTITIES = re.compile(
    r"\s+(?:power|capital|infrastructure|retail|jio|communications|nippon)\b", re.I
)
_RELIANCE_AS_NOUN = re.compile(r"\s+(?:upon\b|on\b(?!\s+track\b))", re.I)

_CURATED = {
    "RELIANCE.NS":("Reliance Industries",("Reliance Industries","RIL","Reliance")),
    "TCS.NS":("Tata Consultancy Services",("Tata Consultancy Services","TCS")),
    "INFY.NS":("Infosys",("Infosys",)),
    "HDFCBANK.NS":("HDFC Bank",("HDFC Bank",)),
    "ICICIBANK.NS":("ICICI Bank",("ICICI Bank",)),
    "SBIN.NS":("State Bank of India",("State Bank of India","SBI")),
    "ITC.NS":("ITC",("ITC",)),
    "BHARTIARTL.NS":("Bharti Airtel",("Bharti Airtel","Airtel")),
    "LT.NS":("Larsen & Toubro",("Larsen & Toubro","Larsen and Toubro","L&T")),
    "HINDUNILVR.NS":("Hindustan Unilever",("Hindustan Unilever","HUL")),
    "AXISBANK.NS":("Axis Bank",("Axis Bank",)),
    "KOTAKBANK.NS":("Kotak Mahindra Bank",("Kotak Mahindra Bank","Kotak Bank")),
    "BAJFINANCE.NS":("Bajaj Finance",("Bajaj Finance",)),
    "HCLTECH.NS":("HCL Technologies",("HCL Technologies","HCLTech")),
    "WIPRO.NS":("Wipro",("Wipro",)),
    "TECHM.NS":("Tech Mahindra",("Tech Mahindra",)),
    "MARUTI.NS":("Maruti Suzuki",("Maruti Suzuki","Maruti")),
    "M&M.NS":("Mahindra & Mahindra",("Mahindra & Mahindra","Mahindra and Mahindra","M&M")),
    "SUNPHARMA.NS":("Sun Pharmaceutical",("Sun Pharmaceutical","Sun Pharma")),
    "DRREDDY.NS":("Dr Reddy's",("Dr Reddy's","Dr. Reddy's","Dr Reddys")),
    "TITAN.NS":("Titan Company",("Titan Company","Titan")),
    "ASIANPAINT.NS":("Asian Paints",("Asian Paints",)),
    "ULTRACEMCO.NS":("UltraTech Cement",("UltraTech Cement","UltraTech")),
    "NTPC.NS":("NTPC",("NTPC",)),
    "POWERGRID.NS":("Power Grid Corporation",("Power Grid Corporation","PowerGrid")),
    "ONGC.NS":("ONGC",("ONGC","Oil and Natural Gas Corporation")),
    "COALINDIA.NS":("Coal India",("Coal India",)),
    "ADANIENT.NS":("Adani Enterprises",("Adani Enterprises",)),
    "ADANIPORTS.NS":("Adani Ports",("Adani Ports",)),
    "TATASTEEL.NS":("Tata Steel",("Tata Steel",)),
    "JSWSTEEL.NS":("JSW Steel",("JSW Steel",)),
    "INDUSINDBK.NS":("IndusInd Bank",("IndusInd Bank",)),
    "HDFCLIFE.NS":("HDFC Life",("HDFC Life",)),
    "SBILIFE.NS":("SBI Life",("SBI Life",)),
    "ICICIPRULI.NS":("ICICI Prudential Life",("ICICI Prudential Life",)),
    "APOLLOHOSP.NS":("Apollo Hospitals Enterprise",("Apollo Hospitals Enterprise","Apollo Hospitals")),
    "BAJAJ-AUTO.NS":("Bajaj Auto",("Bajaj Auto Limited","Bajaj Auto Ltd","Bajaj Auto")),
    "BAJAJFINSV.NS":("Bajaj Finserv",("Bajaj Finserv Limited","Bajaj Finserv Ltd","Bajaj Finserv")),
    "BEL.NS":("Bharat Electronics",("Bharat Electronics Limited","Bharat Electronics Ltd","Bharat Electronics","BEL")),
    "CIPLA.NS":("Cipla",("Cipla Limited","Cipla Ltd","Cipla")),
    "EICHERMOT.NS":("Eicher Motors",("Eicher Motors Limited","Eicher Motors Ltd","Eicher Motors")),
    "ETERNAL.NS":("Eternal Limited",("Eternal Limited","Eternal Ltd","Zomato","Eternal")),
    "GRASIM.NS":("Grasim Industries",("Grasim Industries Limited","Grasim Industries Ltd","Grasim Industries","Grasim")),
    "HINDALCO.NS":("Hindalco Industries",("Hindalco Industries","Hindalco")),
    "INDIGO.NS":("InterGlobe Aviation",("InterGlobe Aviation","IndiGo")),
    "JIOFIN.NS":("Jio Financial Services",("Jio Financial Services Limited","Jio Financial Services","Jio Financial")),
    "MAXHEALTH.NS":("Max Healthcare Institute",("Max Healthcare Institute Limited","Max Healthcare Institute","Max Healthcare")),
    "NESTLEIND.NS":("Nestle India",("Nestle India Limited","Nestle India Ltd","Nestle India","Nestlé India")),
    "SHRIRAMFIN.NS":("Shriram Finance",("Shriram Finance Limited","Shriram Finance Ltd","Shriram Finance")),
    "TATACONSUM.NS":("Tata Consumer Products",("Tata Consumer Products Limited","Tata Consumer Products","Tata Consumer")),
    "TMPV.NS":("Tata Motors Passenger Vehicles",("Tata Motors Passenger Vehicles","Tata Motors Passenger Vehicle","Tata Motors PV")),
    "TRENT.NS":("Trent Limited",("Trent Limited","Trent Ltd","Trent")),
    "^NSEI":("NIFTY 50",("Nifty 50","Nifty50","Nifty")),
    "^NSEBANK":("NIFTY Bank",("Bank Nifty","BankNifty","Nifty Bank")),
}


# Short exchange tickers that are distinctive enough to link when written exactly in capitals. The common-word tickers (BEL,
# ETERNAL, INDIGO, TRENT, TITAN, LT) are not here: they link only through a marker such as RELIANCE.NS, $TRENT or NSE: TRENT,
# or through the company's own name.
_BARE_TICKERS = (
    "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "BHARTIARTL", "KOTAKBANK", "BAJFINANCE", "HCLTECH", "TECHM", "SUNPHARMA", "DRREDDY",
    "ASIANPAINT", "ULTRACEMCO", "POWERGRID", "COALINDIA", "ADANIENT", "ADANIPORTS", "TATASTEEL", "JSWSTEEL", "INDUSINDBK",
    "HDFCLIFE", "SBILIFE", "ICICIPRULI", "APOLLOHOSP", "BAJAJ-AUTO", "BAJAJFINSV", "EICHERMOT", "HINDALCO", "JIOFIN", "MAXHEALTH",
    "NESTLEIND", "SHRIRAMFIN", "TATACONSUM", "TMPV", "HINDUNILVR", "CIPLA", "GRASIM",
)

# Look-alike rejections, keyed by the lower-cased alias. A match is dropped when any rule applies:
#   case          the matched text must be exactly one of these spellings (rules out the common noun or a lower-case use)
#   reject_after  a regex for the text that follows (a subsidiary, a different company, a possessive)
#   reject_before a regex for the text that precedes
#   require_after the match counts only when this regex matches the text that follows (a bare name that is also a word)
# Aliases that are long, unique names carry no rule.
# A word that is also a name (Eternal, Trent, BEL, INDIGO in capitals) links only when the sentence also talks about a company's
# shares or results nearby. A surname, a colour or a country code has no such neighbour.
_STOCK_CONTEXT = r"\b(?:shares?|stocks?|Q[1-4]|results?|earnings|rall(?:y|ies|ied)|profit|brokerage|target\s+price|Sensex|Nifty|NSE|BSE|dividend|order(?:s|\s+book|\s+inflow)?|m(?:arket)?\s*cap)\b"
ALIAS_GUARDS = {
    "itc": {"case": ("ITC",), "reject_after": r"\s+Hotels?\b"},
    "tcs": {"case": ("TCS",)},
    "hul": {"case": ("HUL",)},
    "ril": {"case": ("RIL",)},
    "ntpc": {"case": ("NTPC",), "reject_after": r"\s+Green\b"},
    "ongc": {"case": ("ONGC",), "reject_after": r"\s+Videsh\b"},
    "l&t": {"case": ("L&T",), "reject_after": r"\s+(?:Finance|Technology|Technologies|Mutual|Infotech|Metro|Realty|Housing)\b"},
    "larsen & toubro": {"reject_after": r"\s+(?:Infotech|Technology\s+Services)\b"},
    "larsen and toubro": {"reject_after": r"\s+(?:Infotech|Technology\s+Services)\b"},
    "m&m": {"case": ("M&M",), "reject_after": r"(?:'s|’s)\b|\s+(?:Finance|Financial|Lifespace|Holidays)\b"},
    "mahindra & mahindra": {"reject_after": r"\s+Financial\b"},
    "mahindra and mahindra": {"reject_after": r"\s+Financial\b"},
    "sbi": {"case": ("SBI",), "reject_after": r"\s+(?:General|Funds?|Capital|Securities|Home|Ventures|Pension|Payments?|Caps|Cap)\b"},
    "airtel": {"reject_after": r"\s+(?:Africa|Payments?|Money|Digital)\b"},
    "wipro": {"reject_after": r"\s+(?:Consumer|Enterprises|Lighting|Infrastructure|GE)\b"},
    "titan": {"case": ("Titan", "TITAN"), "reject_after": r"\s+(?:submersible|submarine|sub|tank|missile|rocket|Pharma|Biotech|Intech|Securities|Capital)\b"},
    "coal india": {"case": ("Coal India", "COAL INDIA")},
    "sun pharma": {"reject_after": r"\s+Advanced\b"},
    "apollo hospitals": {"reject_after": r"\s+(?:Tyres?|Micro)\b"},
    "bajaj auto": {"reject_after": r"\s+(?:Finance|Credit|Holdings)\b"},
    "bajaj finserv": {"reject_after": r"\s+(?:Direct|Health|Asset|AMC|Mutual)\b"},
    "bharat electronics": {"reject_after": r"\s+(?:Kolkata)\b"},
    "eternal": {"case": ("Eternal", "ETERNAL"), "context_cases": ("Eternal", "ETERNAL")},
    "indigo": {"case": ("IndiGo", "INDIGO"), "context_cases": ("INDIGO",), "reject_after": r"\s+(?:Paints?|Ink|Blue|Dye|Tower|Books|Ventures)\b"},
    "jio financial": {"reject_after": r"\s+(?:Payments?)\b"},
    "max healthcare": {"reject_after": r"\s+(?:Insurance)\b"},
    "shriram finance": {"reject_after": r"\s+(?:Housing)\b"},
    "tata consumer": {"reject_after": r"\s+(?:Beverages)\b"},
    "trent": {"case": ("Trent", "TRENT"), "context_cases": ("Trent", "TRENT")},
    "bel": {"case": ("BEL",), "context_cases": ("BEL",), "reject_after": r"\s+Air\b"},
}
# Matching ignores case, so a ticker that spells the same as one of the company's own names (Cipla, Grasim, Hindalco) adds nothing
# and must not make that name case-sensitive.
_NAME_WORDS = {a.lower() for _, (n, names) in _CURATED.items() for a in (n, *names)}
_BARE_TICKERS = tuple(t for t in _BARE_TICKERS if t.lower() not in _NAME_WORDS)
for _ticker in _BARE_TICKERS:
    ALIAS_GUARDS.setdefault(_ticker.lower(), {"case": (_ticker,)})


def _build_entities():
    """Add exact-ticker aliases to the curated names. Markers go last so X queries still use the first (human) names."""
    out = {}
    for symbol, (name, aliases) in _CURATED.items():
        aliases = list(aliases)
        if not symbol.startswith("^"):
            ticker = symbol.removesuffix(".NS")
            aliases += [ticker + ".NS", "NSE: " + ticker, "NSE:" + ticker, "$" + ticker]
            if ticker in _BARE_TICKERS:
                aliases.append(ticker)
        out[symbol] = (name, tuple(dict.fromkeys(aliases)))
    return out


ENTITIES = _build_entities()
_MARKER = re.compile(r"\.NS$|^NSE:\s?|^\$")


def _guard_rejects(alias, match, text):
    """True when a look-alike rule drops this occurrence. Marker aliases (RELIANCE.NS, $TRENT, NSE: TRENT) are never dropped."""
    if _MARKER.search(alias):return False
    rule = ALIAS_GUARDS.get(alias.lower())
    if not rule:return False
    tail, head = text[match.end():match.end() + 40], text[max(0, match.start() - 40):match.start()]
    if rule.get("case") and match.group() not in rule["case"]:return True
    if rule.get("reject_after") and re.match(rule["reject_after"], tail, re.I if rule.get("ci_after", True) else 0):return True
    if rule.get("reject_before") and re.search(rule["reject_before"] + r"$", head, re.I):return True
    if rule.get("require_after") and not re.match(rule["require_after"], tail, re.I):return True
    if match.group() in rule.get("context_cases", ()) and not re.search(_STOCK_CONTEXT, text[max(0, match.start() - 80):match.end() + 80], re.I):return True
    return False


# The 50 constituents the widened alias set is meant to cover, from the NIFTY 50 constituent file dated 19 August 2026 as
# republished by a fund house (a secondary copy: the symbols are this project's reading of the company names). Index
# membership is reviewed twice a year, so check it against NSE's own file before relying on it. The directory keeps earlier
# additions that have since left the index (IndusInd Bank, ICICI Prudential Life) and the two NIFTY indices.
NIFTY_50_REFERENCE = {
    "as_of": "2026-08-19",
    "source": "NIFTY 50 constituent file dated 19.08.2026 (secondary copy, not NSE's own file)",
    "symbols": (
        "ADANIENT.NS", "ADANIPORTS.NS", "APOLLOHOSP.NS", "ASIANPAINT.NS", "AXISBANK.NS", "BAJAJ-AUTO.NS", "BAJAJFINSV.NS",
        "BAJFINANCE.NS", "BEL.NS", "BHARTIARTL.NS", "CIPLA.NS", "COALINDIA.NS", "DRREDDY.NS", "EICHERMOT.NS", "ETERNAL.NS",
        "GRASIM.NS", "HCLTECH.NS", "HDFCBANK.NS", "HDFCLIFE.NS", "HINDALCO.NS", "HINDUNILVR.NS", "ICICIBANK.NS", "INDIGO.NS",
        "INFY.NS", "ITC.NS", "JIOFIN.NS", "JSWSTEEL.NS", "KOTAKBANK.NS", "LT.NS", "M&M.NS", "MARUTI.NS", "MAXHEALTH.NS",
        "NESTLEIND.NS", "NTPC.NS", "ONGC.NS", "POWERGRID.NS", "RELIANCE.NS", "SBILIFE.NS", "SBIN.NS", "SHRIRAMFIN.NS",
        "SUNPHARMA.NS", "TATACONSUM.NS", "TATASTEEL.NS", "TCS.NS", "TECHM.NS", "TITAN.NS", "TMPV.NS", "TRENT.NS",
        "ULTRACEMCO.NS", "WIPRO.NS"),
}

def resolve_query(value):
    """Resolve a user-entered issuer name/alias or exact ticker, not arbitrary URLs."""
    query=str(value or '').strip()
    if not query or query.upper()=='ALL':return 'ALL'
    if query.upper() in ENTITIES:return query.upper()
    normalize=lambda text:re.sub(r'[^a-z0-9&]+','',text.lower())
    key=normalize(query)
    matches=set()
    for symbol,(name,aliases) in ENTITIES.items():
        choices=(name,*aliases,symbol.removesuffix('.NS'))
        if any(normalize(choice)==key for choice in choices):matches.add(symbol)
    if len(matches)==1:return matches.pop()
    return query.upper()  # Format validation and unsupported-coverage status stay explicit.


def _accepts(alias, match, text):
    """The linker's rules for one occurrence of one alias."""
    tail=text[match.end():]
    if alias == 'Reliance':
        # The short alias is also an ordinary noun. Require proper
        # name casing or an explicit ticker marker, even inside an
        # excerpt. Rule out generic uses in sentence/title case.
        ticker_marker = text[match.start()-1:match.start()] == '$' or bool(
            re.match(r'\.NS\b', tail, re.I))
        if not ticker_marker and (
            not match.group()[0].isupper()
            or _OTHER_RELIANCE_ENTITIES.match(tail)
            or _RELIANCE_AS_NOUN.match(tail)
        ):
            return False
    if _guard_rejects(alias,match,text):return False
    tail=tail[:25].lower()
    if alias.lower()=="sbi" and re.match(r"\s+(life|cards|card|mutual)\b",tail):return False
    if alias.lower()=="nifty" and (re.search(r"bank\s+$",text[:match.start()],re.I) or re.match(r"\s+(bank|it|auto|pharma|midcap|smallcap|next|financial)\b",tail)):return False
    return True


def _occurrences(alias, text):
    if alias.lower() not in text.lower():return
    for match in re.finditer(r"(?<!\w)"+re.escape(alias)+r"(?!\w)",text,re.I):
        if _accepts(alias,match,text):yield match


def link_entities(text,limit=8):
    return [dict(row) for row in _linked(text)[:limit]]


@lru_cache(maxsize=20000)
def _linked(text):
    found=[]
    for symbol,(name,aliases) in ENTITIES.items():
        for alias in sorted(aliases,key=len,reverse=True):
            match=next(_occurrences(alias,text),None)
            if match:
                found.append({"symbol":symbol,"name":name,"mention":match.group(),"start":match.start(),"end":match.end(),
                              "method":"curated_exact_alias","confidence_kind":"rule_match_not_probability"})
                break
    return tuple(sorted(found,key=lambda row:row['start']))


def first_mention_end(text, name, mention):
    """End offset of the earliest mention of one linked company, under any of its names. None when there is none."""
    aliases={mention}
    for candidate,names in ENTITIES.values():
        if candidate==name:aliases.update(names)
    ends=[match.end() for alias in aliases for match in _occurrences(alias,text)]
    if ends:return min(ends)
    match=re.search(re.escape(mention),text,re.I)
    return match.end() if match else None


def target_context(headline,entity,span=None):
    """Observable clause + target-centred crop. Never use other entities' labels."""
    if span is not None:
        # Serving uses the linker's validated occurrence. Preserve the legacy
        # two-argument path for reproducing the saved training protocol.
        if not isinstance(span,(tuple,list)) or len(span)!=2 or any(type(i) is not int for i in span):return None
        start,end=span
        if not entity or not 0<=start<end<=len(headline) or headline[start:end].casefold()!=entity.casefold():return None
        matches=re.finditer(r'(?<!\w)'+re.escape(entity)+r'(?!\w)',headline,re.I)
        if not any(m.span()==(start,end) for m in matches):return None
        left,right=0,len(headline)
        for separator in re.finditer(r'\s*(?:;|\bwhile\b|\bwhereas\b|\bbut\b)\s*',headline,re.I):
            if separator.end()<=start:left=separator.end()
            elif separator.start()>=end:right=separator.start();break
        crop_start=max(left,start-110);crop_end=min(right,end+150)
        crop=headline[crop_start:crop_end]
        marked=crop[:start-crop_start]+'TARGET'+crop[end-crop_start:]
        return {'text':marked,'evidence':crop,'entity':entity,'method':'observable_target_span_clause',
                'mention_span':[start,end],'evidence_span':[crop_start,crop_end]}
    match=re.search(re.escape(entity),headline,re.I) if entity else None
    if match is None:return None
    clauses=re.split(r"\s*(?:;|\bwhile\b|\bwhereas\b|\bbut\b)\s*",headline,flags=re.I)
    clause=next((c for c in clauses if re.search(re.escape(entity),c,re.I)),headline)
    local=re.search(re.escape(entity),clause,re.I)
    start=max(0,local.start()-110);end=min(len(clause),local.end()+150)
    crop=clause[start:end]
    marked=re.sub(re.escape(entity),"TARGET",crop,flags=re.I)
    return {"text":marked,"evidence":crop,"entity":entity,"method":"observable_target_clause"}
