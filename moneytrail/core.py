from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
from dataclasses import asdict, dataclass
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

import networkx as nx
import pandas as pd

REQUIRED = ("transaction_id", "timestamp", "sender_account_id", "receiver_account_id", "amount", "currency", "payment_format")
ALIASES = {
    "transaction_id": ("transaction_id", "tx_id", "TransactionID", "Transaction Id"),
    "timestamp": ("timestamp", "Timestamp", "Date", "date"),
    "sender_account_id": ("sender_account_id", "sender_id", "from_account", "From Account", "From Bank Account"),
    "receiver_account_id": ("receiver_account_id", "receiver_id", "to_account", "To Account", "To Bank Account"),
    "sender_bank": ("sender_bank", "from_bank", "From Bank"), "receiver_bank": ("receiver_bank", "to_bank", "To Bank"),
    "amount": ("amount", "amount_paid", "Amount Paid", "Amount", "amount_received", "Amount Received"),
    "currency": ("currency", "payment_currency", "Payment Currency", "Currency", "receiving_currency", "Receiving Currency"),
    "payment_format": ("payment_format", "Payment Format", "type"),
    "laundering_label": ("laundering_label", "is_laundering", "Is Laundering"),
}

@dataclass(frozen=True)
class RuleMatch:
    match_id: str
    rule_code: str
    anchor_account: str
    start: pd.Timestamp
    end: pd.Timestamp
    transaction_ids: tuple[str, ...]
    parameters: dict[str, Any]
    observed: dict[str, Any]

def load_frame(source: Any, *, rates: dict[str, float] | None = None, hmac_key: bytes = b"moneytrail-demo-key", timezone: str = "Asia/Karachi") -> tuple[pd.DataFrame, dict[str, int]]:
    if isinstance(source, pd.DataFrame):
        raw = source.copy()
    elif hasattr(source, "name") and str(source.name).lower().endswith(".parquet"):
        raw = pd.read_parquet(source)
    elif isinstance(source, (str, Path)) and str(source).lower().endswith((".parquet", ".pq")):
        raw = pd.read_parquet(source)
    else:
        raw = pd.read_csv(source)
    cols = list(dict.fromkeys([*ALIASES, "sender_bank", "receiver_bank", "laundering_label"]))
    mapped: dict[str, Any] = {}
    errors: dict[str, int] = {}
    for field in cols:
        aliases=ALIASES.get(field,(field,))
        if field=="currency" and not any(x in raw.columns for x in ("payment_currency","Payment Currency","Payment Currency")):
            aliases=("receiving_currency","Receiving Currency",*aliases)
        source_col = next((x for x in aliases if x in raw.columns), None)
        if source_col is not None:
            mapped[field] = raw[source_col]
        elif field=="transaction_id":
            generated=[]
            for pos,(_,row) in enumerate(raw.iterrows()):
                digest=hashlib.sha256((str(pos)+"|"+"|".join(map(str,row.tolist()))).encode()).hexdigest()[:20]
                generated.append("SRC-"+digest)
            mapped[field]=pd.Series(generated,index=raw.index)
        elif field in REQUIRED:
            errors[f"missing:{field}"] = len(raw)
            mapped[field] = pd.Series([None] * len(raw), index=raw.index)
        else:
            mapped[field] = pd.Series([None] * len(raw), index=raw.index)
    d = pd.DataFrame(mapped)
    # Arrow-backed pandas columns can raise on boolean combination when the
    # frame has zero rows. Return a typed, canonical empty frame before any
    # row-level validation so an empty upload gets a useful validation error.
    if raw.empty:
        for column in ("transaction_id", "sender_account_id", "receiver_account_id", "sender_bank", "receiver_bank", "currency", "payment_format", "amount", "timestamp", "laundering_label", "rate", "amount_pkr", "sender_key", "receiver_key"):
            if column not in d:
                d[column] = pd.Series(dtype="object")
        return d, {
            "input": 0, "accepted": 0, "rejected": 0, "conflicts": 0,
            "duplicates": 0,
            "missing_fields": sorted(k.split(":", 1)[1] for k in errors if k.startswith("missing:")),
            "missing_required_rows": 0, "invalid_amount_rows": 0,
            "invalid_timestamp_rows": 0, "unsupported_currency_rows": 0,
            "unsupported_currencies": [],
        }
    def normalize_time(value: Any) -> pd.Timestamp:
        try:
            stamp = pd.Timestamp(value)
            if pd.isna(stamp): return pd.NaT
            if stamp.tzinfo is None: stamp = stamp.tz_localize(timezone, ambiguous="NaT", nonexistent="NaT")
            return stamp.tz_convert("UTC")
        except (TypeError, ValueError, OverflowError):
            return pd.NaT
    d["timestamp"] = pd.to_datetime(d.timestamp.map(normalize_time), errors="coerce", utc=True)
    d["transaction_id"] = d.transaction_id.astype("string").str.strip()
    for f in ("sender_account_id", "receiver_account_id"):
        d[f] = d[f].astype("string").str.strip()
    d["amount"] = pd.to_numeric(d.amount, errors="coerce")
    d["currency"] = d.currency.astype("string").str.upper().fillna("")
    d["payment_format"] = d.payment_format.astype("string").str.upper().fillna("UNKNOWN")
    rate_map = {"PKR": 1.0, **(rates or {})}
    d["rate"] = d.currency.map(rate_map)
    missing_required_rows = int(d[list(REQUIRED)].isna().any(axis=1).sum())
    invalid_amount_rows = int((~d.amount.map(lambda x: pd.notna(x) and float(x) > 0)).sum())
    invalid_timestamp_rows = int(d.timestamp.isna().sum())
    unsupported_currency_rows = int(d.rate.isna().sum())
    unknown_currencies = sorted(str(v) for v in d.loc[d.rate.isna(), "currency"].dropna().unique())
    invalid = d[list(REQUIRED)].isna().any(axis=1) | d.transaction_id.eq("") | d.sender_account_id.eq("") | d.receiver_account_id.eq("") | d.timestamp.isna() | ~d.amount.map(lambda x: pd.notna(x) and float(x) > 0) | d.rate.isna()
    rejected = int(invalid.sum())
    d = d.loc[~invalid].copy()
    d["amount_pkr"] = d.amount.astype(float) * d.rate.astype(float)
    payload = ["timestamp", "sender_account_id", "receiver_account_id", "amount", "currency", "payment_format"]
    conflict_ids = d.groupby("transaction_id", dropna=False)[payload].nunique(dropna=False).gt(1).any(axis=1)
    conflicts = set(conflict_ids[conflict_ids].index.astype(str))
    conflict_count = int(d.transaction_id.isin(conflicts).sum())
    d = d.loc[~d.transaction_id.isin(conflicts)].drop_duplicates("transaction_id", keep="first").copy()
    duplicate_count = max(0, len(raw) - rejected - conflict_count - len(d))
    d["sender_key"] = d.sender_account_id.map(lambda x: hmac.new(hmac_key, str(x).encode(), hashlib.sha256).hexdigest())
    d["receiver_key"] = d.receiver_account_id.map(lambda x: hmac.new(hmac_key, str(x).encode(), hashlib.sha256).hexdigest())
    d["sender_bank"] = d.sender_bank.fillna("UNKNOWN")
    d["receiver_bank"] = d.receiver_bank.fillna("UNKNOWN")
    d["laundering_label"] = pd.to_numeric(d.laundering_label, errors="coerce")
    d = d.sort_values(["timestamp", "transaction_id"], kind="stable").reset_index(drop=True)
    return d, {
        "input": len(raw), "accepted": len(d), "rejected": rejected + conflict_count,
        "conflicts": conflict_count, "duplicates": duplicate_count,
        "missing_fields": sorted(k.split(":", 1)[1] for k in errors if k.startswith("missing:")),
        "missing_required_rows": missing_required_rows,
        "invalid_amount_rows": invalid_amount_rows,
        "invalid_timestamp_rows": invalid_timestamp_rows,
        "unsupported_currency_rows": unsupported_currency_rows,
        "unsupported_currencies": unknown_currencies,
    }

def synthetic(seed: int = 42, include_a17: bool = True) -> pd.DataFrame:
    rows: list[list[Any]] = []
    base = pd.Timestamp("2026-01-01 09:10:00", tz="UTC")
    def tx(i: str, t: pd.Timestamp, s: str, sb: str, r: str, rb: str, amt: int, fmt: str = "TRANSFER", label: int = 1) -> None:
        rows.append([i, t, s, sb, r, rb, amt, "PKR", fmt, label])
    if include_a17:
        for i in range(23):
            tx(f"A17-IN-{i+1:02}", base + pd.Timedelta(minutes=750*i/22), f"S{i+1:02}", f"BANK-{i%6+1}", "A17", "BANK-A", 64000 if i == 0 else 63500)
        for i, (dst, amt) in enumerate((("B04", 540000), ("B09", 480000), ("B12", 352000))):
            tx(f"A17-OUT-{i+1}", base + pd.Timedelta(hours=13, minutes=10+i*30), "A17", "BANK-A", dst, f"BANK-{i+1}", amt)
    # Benign look-alikes and ordinary activity.
    for j in range(120):
        t = base + pd.Timedelta(days=2+j//12, hours=j%12)
        tx(f"LEG-{j:03}", t, f"EMP-{j%9}", "BANK-L", f"MER-{j%5}", "BANK-M", 2000 + ((j*7919+seed) % 48000), ("UTILITY" if j%3 == 0 else "MERCHANT"), 0)
    payroll_time=base+pd.Timedelta(days=4)
    for i in range(9):
        tx(f"PAYROLL-{i}",payroll_time+pd.Timedelta(minutes=i),"PAYROLL-CO","BANK-P",f"EMPLOYEE-{i}","BANK-P",65000,"SALARY",0)
    for i in range(10):
        tx(f"MERCHANT-IN-{i}",payroll_time+pd.Timedelta(hours=2,minutes=i),f"SHOPPER-{i}","BANK-C","SHOP-01","BANK-C",3000+i*100,"MERCHANT",0)
    # Independent positive fixtures for each typology.
    t = base + pd.Timedelta(days=10)
    for i in range(8): tx(f"R1-{i}",t+pd.Timedelta(minutes=i),f"R1S{i}","B1","R1H","B2",10000+i)
    for i in range(8): tx(f"R2-{i}",t+pd.Timedelta(hours=1,minutes=i),"R2H","B1",f"R2R{i}","B2",12000+i)
    for i in range(3): tx(f"R4A-{i}",t+pd.Timedelta(hours=2,minutes=i),"R4S","B1",f"R4M{i}","B2",20000)
    for i in range(3): tx(f"R4B-{i}",t+pd.Timedelta(hours=3,minutes=i),f"R4M{i}","B2","R4D","B3",18000)
    for i in range(3): tx(f"R5I-{i}",t+pd.Timedelta(hours=4,minutes=i),f"R5S{i}","B1","R5H","B2",10000)
    for i,(r,a) in enumerate((("R5D0",10000),("R5D1",8000),("R5D2",6000))): tx(f"R5O-{i}",t+pd.Timedelta(hours=5,minutes=i),"R5H","B2",r,"B3",a)
    for i,(s,r,a) in enumerate((("CY0","CY1",9000),("CY1","CY2",8500),("CY2","CY0",8000))): tx(f"R6-{i}",t+pd.Timedelta(hours=6,minutes=i),s,"B1",r,"B2",a)
    for i,(s,r,a) in enumerate((("ST0","ST1",10000),("ST1","ST2",9000),("ST2","ST3",8100))): tx(f"R7-{i}",t+pd.Timedelta(hours=7,minutes=i),s,"B1",r,"B2",a)
    for i in range(3): tx(f"R8-{i}",t+pd.Timedelta(days=1,minutes=i),"CASH-A","B1",f"CASH-DEST-{i}","B2",2500000,"CASH_DEPOSIT")
    return pd.DataFrame(rows, columns=["transaction_id","timestamp","sender_account_id","sender_bank","receiver_account_id","receiver_bank","amount","currency","payment_format","laundering_label"])

def build_graph(d: pd.DataFrame) -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    for r in d.to_dict("records"):
        g.add_edge(r["sender_account_id"], r["receiver_account_id"], key=str(r["transaction_id"]), **r)
    return g

def ensure_pkr_amounts(frame: pd.DataFrame, rates: dict[str, float] | None = None) -> pd.DataFrame:
    """Return a copy with a finite, positive PKR amount for every row.

    PKR values can be derived from amount. Other currencies require an explicit
    conversion rate unless a valid normalized amount_pkr was already supplied.
    """
    d = frame.copy()
    if "amount" not in d:
        if "amount_pkr" not in d:
            raise ValueError("Transactions require amount or normalized amount_pkr")
        d["amount"] = d["amount_pkr"]
    amount = pd.to_numeric(d["amount"], errors="coerce")
    if "currency" not in d:
        if "amount_pkr" not in d:
            raise ValueError("Currency is required unless amount_pkr is already normalized")
        currency = pd.Series("PKR", index=d.index)
    else:
        currency = d["currency"].astype("string").str.upper().fillna("")
    if "amount_pkr" in d:
        pkr = pd.to_numeric(d["amount_pkr"], errors="coerce")
    else:
        pkr = pd.Series(float("nan"), index=d.index, dtype="float64")
    missing = pkr.isna()
    pkr.loc[missing & currency.eq("PKR")] = amount.loc[missing & currency.eq("PKR")]
    rate_map = {str(k).upper(): float(v) for k, v in (rates or {}).items()}
    for c in currency[missing & ~currency.eq("PKR")].dropna().unique():
        if c not in rate_map:
            raise ValueError(f"Missing configured PKR conversion rate for currency {c or '<blank>'}")
        mask = missing & currency.eq(c)
        pkr.loc[mask] = amount.loc[mask] * rate_map[c]
    if pkr.isna().any() or (~pkr.map(lambda x: pd.notna(x) and float(x) > 0)).any():
        raise ValueError("Every transaction needs a finite positive normalized PKR amount")
    d["amount_pkr"] = pkr.astype(float)
    return d

def detect(d: pd.DataFrame, *, ctr_threshold: int = 3_000_000, cash_formats: tuple[str,...] = ("CASH", "CASH_DEPOSIT", "CASH_WITHDRAWAL"), rates: dict[str,float] | None = None) -> tuple[list[RuleMatch], nx.MultiDiGraph]:
    d = ensure_pkr_amounts(d, rates)
    g = build_graph(d); matches: dict[tuple[str,str,tuple[str,...]],RuleMatch] = {}
    def add(rule: str, anchor: str, edges: list[dict], params: dict, obs: dict) -> None:
        if not edges: return
        ids=tuple(sorted({str(e["transaction_id"]) for e in edges}))
        key=(rule,anchor,ids)
        matches.setdefault(key,RuleMatch(hashlib.sha1(repr(key).encode()).hexdigest()[:16],rule,anchor,min(e["timestamp"] for e in edges),max(e["timestamp"] for e in edges),ids,params,obs))
    def windows(group: pd.DataFrame, hours: int):
        for end in group.timestamp.drop_duplicates().sort_values():
            w=group[(group.timestamp<=end)&(group.timestamp>=end-pd.Timedelta(hours=hours))]
            yield end,w
    for account, group in d.groupby("receiver_account_id"):
        for _,w in windows(group,48):
            n=w.sender_account_id.nunique()
            if n>=8:add("R1",account,w.to_dict("records"),{"distinct_senders":8,"window_hours":48},{"distinct_senders":n})
    for account, group in d.groupby("sender_account_id"):
        for _,w in windows(group,48):
            n=w.receiver_account_id.nunique()
            if n>=8:add("R2",account,w.to_dict("records"),{"distinct_receivers":8,"window_hours":48},{"distinct_receivers":n})
    accounts=set(d.sender_account_id)|set(d.receiver_account_id)
    for account in accounts:
        inc=d[d.receiver_account_id.eq(account)].sort_values("timestamp"); out=d[d.sender_account_id.eq(account)].sort_values("timestamp")
        # R3: choose a 48-hour incoming/outgoing observation; all forwarding follows last receipt within six hours.
        for last in inc.timestamp.drop_duplicates():
            ii=inc[(inc.timestamp>=last-pd.Timedelta(hours=48))&(inc.timestamp<=last)]
            all_out=out[(out.timestamp>last)&(out.timestamp<=last+pd.Timedelta(hours=48))]
            oo=all_out[all_out.timestamp<=last+pd.Timedelta(hours=6)]
            # The final receipt in the matched inflow batch must precede every
            # onward transfer. Earlier partial windows are not a pass-through.
            later_receipts = inc[(inc.timestamp>last)&(inc.timestamp<oo.timestamp.min())] if len(oo) else inc.iloc[0:0]
            if len(ii) and len(oo) and len(oo)==len(all_out) and later_receipts.empty and oo.timestamp.max()-ii.timestamp.min()<=pd.Timedelta(hours=48):
                ratio=float(oo.amount_pkr.sum()/ii.amount_pkr.sum())
                if ratio>=.90:add("R3",account,pd.concat([ii,oo]).to_dict("records"),{"ratio":.90,"window_hours":48,"forward_hours":6},{"ratio":ratio,"in_pkr":float(ii.amount_pkr.sum()),"out_pkr":float(oo.amount_pkr.sum())})
        mix=pd.concat([inc.assign(_dir="in"),out.assign(_dir="out")]).sort_values("timestamp")
        for _,w in windows(mix,48):
            ii=w[w._dir.eq("in")]; oo=w[w._dir.eq("out")]
            if not len(ii) or not len(oo):continue
            ratio=float(oo.amount_pkr.sum()/ii.amount_pkr.sum())
            if ii.sender_account_id.nunique()>=3 and oo.receiver_account_id.nunique()>=3 and ratio>=.80:
                add("R5",account,w.to_dict("records"),{"senders":3,"receivers":3,"ratio":.80,"window_hours":48},{"senders":int(ii.sender_account_id.nunique()),"receivers":int(oo.receiver_account_id.nunique()),"ratio":ratio})
        cash=d[d.sender_account_id.eq(account)&d.payment_format.isin(cash_formats)].sort_values("timestamp")
        for _,w in windows(cash,24*7):
            qual=w[(w.amount_pkr>=.8*ctr_threshold)&(w.amount_pkr<ctr_threshold)]
            if len(qual)>=3:add("R8",account,qual.to_dict("records"),{"count":3,"window_days":7,"T":ctr_threshold},{"count":len(qual),"T":ctr_threshold})
    # R4: common source, >=3 distinct intermediaries, all connect to one sink in a shared 48h span.
    for source in d.sender_account_id.unique():
        outs=d[d.sender_account_id.eq(source)]
        mids=outs.receiver_account_id.unique()
        for sink in d.receiver_account_id.unique():
            mids_to_sink=set(d.loc[d.receiver_account_id.eq(sink),"sender_account_id"])
            common=set(mids)&mids_to_sink
            if len(common)<3:continue
            first=outs[outs.receiver_account_id.isin(common)]
            second=d[d.sender_account_id.isin(common)&d.receiver_account_id.eq(sink)]
            combo=pd.concat([first,second]).sort_values("timestamp")
            for end,w in windows(combo,48):
                ws=w[w.sender_account_id.eq(source)|w.receiver_account_id.eq(sink)]
                mids_here=set(ws.loc[ws.sender_account_id.eq(source),"receiver_account_id"])&set(ws.loc[ws.receiver_account_id.eq(sink),"sender_account_id"])
                if len(mids_here)>=3:add("R4",source,ws.to_dict("records"),{"intermediates":3,"common_receiver":sink,"window_hours":48},{"intermediates":len(mids_here),"receiver":sink})
    # R6/R7 use bounded time-ordered transaction-edge searches, preserving parallel edges.
    adjacency: dict[str,list[dict]]={}
    for e in d.to_dict("records"): adjacency.setdefault(e["sender_account_id"],[]).append(e)
    for v in adjacency: adjacency[v].sort(key=lambda e:(e["timestamp"],str(e["transaction_id"])))
    for start in adjacency:
        def dfs(node:str,path:list[dict],seen:set[str]):
            if path and node==start and 2<=len(path)<=6 and path[-1]["timestamp"]-path[0]["timestamp"]<=pd.Timedelta(days=7):
                add("R6",start,path,{"max_edges":6,"window_days":7},{"edges":len(path)}); return
            if len(path)>=6:return
            for e in adjacency.get(node,[]):
                dst=e["receiver_account_id"]
                if path and e["timestamp"]<=path[-1]["timestamp"]:continue
                if dst==start:
                    if len(path)+1>=2:dfs(dst,path+[e],seen)
                elif dst not in seen:dfs(dst,path+[e],seen|{dst})
        dfs(start,[],{start})
        def stack(node:str,path:list[dict]):
            if len(path)>=3:add("R7",start,path,{"min_edges":3,"retention":.8,"hop_hours":24},{"edges":len(path)})
            if len(path)>=8:return
            for e in adjacency.get(node,[]):
                if path and (e["timestamp"]<=path[-1]["timestamp"] or e["timestamp"]-path[-1]["timestamp"]>pd.Timedelta(hours=24) or float(e["amount_pkr"])<.8*float(path[-1]["amount_pkr"])):continue
                if any(x["transaction_id"]==e["transaction_id"] for x in path):continue
                stack(e["receiver_account_id"],path+[e])
        stack(start,[])
    found=list(matches.values())
    # Suppress nested sliding-window duplicates while retaining the maximal
    # evidence window for a given account/rule. Disjoint episodes remain separate.
    keep=[]
    for match in found:
        ids=set(match.transaction_ids)
        nested=any(other.rule_code==match.rule_code and other.anchor_account==match.anchor_account
                   and ids < set(other.transaction_ids)
                   and max(match.start,other.start)<=min(match.end,other.end)
                   for other in found)
        if not nested: keep.append(match)
    return keep,g

def build_cases(d:pd.DataFrame, matches:list[RuleMatch], scores:dict[str,float] | None=None) -> list[dict[str,Any]]:
    """Union alerts sharing an account within the report's seven-day horizon."""
    parent=list(range(len(matches)))
    def find(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]; i=parent[i]
        return i
    def union(a,b):
        ra,rb=find(a),find(b)
        if ra!=rb: parent[rb]=ra
    tx_accounts={str(r.transaction_id):{str(r.sender_account_id),str(r.receiver_account_id)} for r in d.itertuples()}
    account_sets=[set().union(*(tx_accounts.get(t,set()) for t in m.transaction_ids)) for m in matches]
    horizon=pd.Timedelta(days=7)
    for i,a in enumerate(matches):
        for j in range(i+1,len(matches)):
            b=matches[j]
            gap=max(pd.Timedelta(0),max(a.start,b.start)-min(a.end,b.end))
            if gap<=horizon and account_sets[i].intersection(account_sets[j]): union(i,j)
    groups:dict[int,list[int]]={}
    for i in range(len(matches)):groups.setdefault(find(i),[]).append(i)
    tx_by_id=d.set_index(d.transaction_id.astype(str),drop=False)
    cases=[]
    for indices in groups.values():
        ms=[matches[i] for i in indices]; ids=sorted({t for m in ms for t in m.transaction_ids})
        evidence=tx_by_id.loc[ids].copy().reset_index(drop=True)
        freq:dict[str,int]={}
        for aset in (account_sets[i] for i in indices):
            for account in aset:freq[account]=freq.get(account,0)+1
        anchor=sorted(freq,key=lambda a:(-freq[a],a))[0]
        best=max((float((scores or {}).get(t,0.0)) for t in ids),default=0.0)
        case_id="CASE-"+hashlib.sha1("|".join(ids).encode()).hexdigest()[:10].upper()
        cases.append({"case_id":case_id,"account":anchor,"matches":ms,"ids":ids,"evidence":evidence,
                      "amount":float(evidence.amount_pkr.sum()),"score":best if scores else None,
                      "start":min(m.start for m in ms),"end":max(m.end for m in ms)})
    cases.sort(key=lambda c:(c["score"] if c["score"] is not None else 0,c["amount"]),reverse=True)
    return cases

def temporal_features(d:pd.DataFrame) -> pd.DataFrame:
    feature_columns = ["amount", "cross_bank", "hour"] + [
        f"{direction}_{suffix}_{window}"
        for direction in ("sender", "receiver")
        for suffix, window in (("count", "1h"), ("count", "24h"), ("count", "7d"), ("counterparties", "24h"))
    ]
    if d.empty:
        return pd.DataFrame(columns=feature_columns, index=pd.Index([], name="transaction_id"))
    out=[]
    for r in d.sort_values(["timestamp","transaction_id"]).to_dict("records"):
        hist=d[d.timestamp<r["timestamp"]]
        row={"transaction_id":r["transaction_id"],"amount":float(r["amount_pkr"]),"cross_bank":int(r["sender_bank"]!=r["receiver_bank"]),"hour":r["timestamp"].hour}
        for name,acct in (("sender",r["sender_account_id"]),("receiver",r["receiver_account_id"])):
            prior=hist[(hist.sender_account_id.eq(acct))|(hist.receiver_account_id.eq(acct))]
            row[f"{name}_count_1h"]=int((prior.timestamp>=r["timestamp"]-pd.Timedelta(hours=1)).sum())
            row[f"{name}_count_24h"]=int((prior.timestamp>=r["timestamp"]-pd.Timedelta(hours=24)).sum())
            row[f"{name}_count_7d"]=int((prior.timestamp>=r["timestamp"]-pd.Timedelta(days=7)).sum())
            row[f"{name}_counterparties_24h"]=int(pd.concat([prior.loc[prior.sender_account_id.eq(acct),"receiver_account_id"],prior.loc[prior.receiver_account_id.eq(acct),"sender_account_id"]]).nunique())
        out.append(row)
    return pd.DataFrame(out).set_index("transaction_id")

def train_models(d:pd.DataFrame, features:pd.DataFrame, seed:int=42) -> dict[str,Any]:
    """Fit B2/B3 only from known labels; split on time and never expose IDs as features."""
    from lightgbm import LGBMClassifier
    from sklearn.metrics import average_precision_score, precision_recall_curve
    labels=d.set_index("transaction_id").laundering_label.reindex(features.index)
    known=labels.notna(); X=features.loc[known].copy(); y=labels.loc[known].astype(int)
    order=d.drop_duplicates("timestamp").sort_values("timestamp").timestamp
    t1=order.iloc[max(0,int(len(order)*.6)-1)]; t2=order.iloc[max(0,int(len(order)*.8)-1)]
    ts=d.set_index("transaction_id").timestamp.reindex(X.index)
    train=ts<=t1; valid=(ts>t1)&(ts<=t2); test=ts>t2
    if y[train].nunique()<2: raise ValueError("Training split needs both labeled classes")
    common=dict(n_estimators=100,max_depth=5,learning_rate=.05,class_weight="balanced",random_state=seed,verbosity=-1,n_jobs=2)
    b2cols=[c for c in X if c in ("amount","cross_bank","hour") or c.endswith("_count_1h") or c.endswith("_count_24h")]
    result={"splits":{"train":int(train.sum()),"validation":int(valid.sum()),"test":int(test.sum())},"models":{},"test_ids":list(X.index[test]),"test_labels":y[test].astype(int)}
    for name,cols in (("B2",b2cols),("B3",list(X.columns))):
        model=LGBMClassifier(**common); model.fit(X.loc[train,cols],y[train])
        scores=pd.Series(model.predict_proba(X[cols])[:,1],index=X.index)
        test_scores=scores[test]; test_y=y[test]
        result["models"][name]={"model":model,"features":cols,"scores":scores,"pr_auc":float(average_precision_score(test_y,test_scores)) if test_y.nunique()>1 else None}
    # Threshold and explanation are real model output; failures remain explicit.
    try:
        import shap
        model=result["models"]["B3"]["model"]
        result["explainer"]=shap.TreeExplainer(model)
    except Exception as exc:
        result["explainer_error"]=str(exc)
    return result

def evaluate_b0_b3(d:pd.DataFrame, features:pd.DataFrame, matches:list[RuleMatch], bundle:dict[str,Any]) -> dict[str,Any]:
    """Evaluate fixed B0/B1 rankings and fitted B2/B3 on the held-out time tail."""
    from sklearn.metrics import average_precision_score
    ids=list(bundle["test_ids"]); y=bundle["test_labels"].reindex(ids).astype(int)
    if not ids or y.nunique()<2:
        return {"status":"not measurable: temporal test split needs both classes","rows":len(ids)}
    f=features.reindex(ids)
    # B0 fixed threshold counters: amount/CTR scale and prior 24h account activity.
    b0=pd.concat([f.amount/3_000_000, f.sender_count_24h/8, f.receiver_count_24h/8],axis=1).max(axis=1).clip(0,1)
    matched={tid for m in matches for tid in m.transaction_ids}
    b1=pd.Series([1.0 if tid in matched else 0.0 for tid in ids],index=ids)
    rankings={"B0":b0,"B1":b1,"B2":bundle["models"]["B2"]["scores"].reindex(ids),"B3":bundle["models"]["B3"]["scores"].reindex(ids)}
    positives=int(y.sum()); rows=[]
    for name,scores in rankings.items():
        valid=scores.notna(); yy=y[valid]; ss=scores[valid]
        pr=float(average_precision_score(yy,ss)) if yy.nunique()>1 else None
        order=ss.sort_values(ascending=False,kind="stable").index
        metrics={"model":name,"pr_auc":pr,"test_transactions":int(valid.sum()),"positives":int(yy.sum())}
        for mult in (1,2,5):
            k=min(len(order),max(1,positives*mult)); chosen=order[:k]; confirmed=int(yy.reindex(chosen).sum())
            metrics[f"precision_at_{mult}R"]=confirmed/k if k else None
            metrics[f"recall_at_{mult}R"]=confirmed/positives if positives else None
            metrics[f"FAC_at_{mult}R"]=(k-confirmed)/confirmed if confirmed else None
        rows.append(metrics)
    return {"status":"measured on temporal synthetic test split","rows":rows,"positive_test_count":positives}

def reason_codes(model_bundle:dict[str,Any],features:pd.DataFrame,transaction_id:str,limit:int=5)->list[dict[str,Any]]:
    model=model_bundle["models"]["B3"]["model"]; cols=model_bundle["models"]["B3"]["features"]
    explainer=model_bundle.get("explainer")
    if explainer is None: return []
    values=explainer.shap_values(features.loc[[transaction_id],cols])
    if isinstance(values,list):values=values[-1]
    vals=values[0]
    idx=sorted(range(len(vals)),key=lambda i:abs(float(vals[i])),reverse=True)[:limit]
    return [{"feature":cols[i],"contribution":float(vals[i]),"value":float(features.loc[transaction_id,cols[i]])} for i in idx]

def init_db(path:Path=Path("moneytrail.sqlite3")) -> sqlite3.Connection:
    c=sqlite3.connect(path); c.execute("pragma foreign_keys=on")
    c.executescript("""create table if not exists datasets(dataset_id text primary key, name text, created_at text default current_timestamp, row_count integer);
    create table if not exists cases(case_id text primary key,dataset_id text,anchor text,pattern text,score real,status text default 'New',created_at text default current_timestamp);
    create table if not exists case_transactions(case_id text,transaction_id text,role text,primary key(case_id,transaction_id),foreign key(case_id) references cases(case_id));
    create table if not exists rule_matches(match_id text primary key,case_id text,rule_code text,anchor text,start_time text,end_time text,transaction_ids text,parameters text,observed text);
    create table if not exists decisions(decision_id integer primary key,case_id text,decision text,note text,created_at text default current_timestamp);
    create table if not exists config(config_key text primary key,value text);"""); c.commit(); return c

def persist_pipeline(d:pd.DataFrame,matches:list[RuleMatch],cases:list[dict[str,Any]],name:str,path:Path=Path("moneytrail.sqlite3"))->str:
    """Idempotently persist dataset/case/rule/evidence records for the local analyst workflow."""
    dataset_id=hashlib.sha256("|".join(d.transaction_id.astype(str)).encode()).hexdigest()[:20]
    con=init_db(path)
    with con:
        con.execute("insert or ignore into datasets(dataset_id,name,row_count) values(?,?,?)",(dataset_id,name,len(d)))
        for case in cases:
            patterns=",".join(sorted({m.rule_code for m in case["matches"]}))
            con.execute("insert into cases(case_id,dataset_id,anchor,pattern,score,status) values(?,?,?,?,?,coalesce((select status from cases where case_id=?),'New')) on conflict(case_id) do update set dataset_id=excluded.dataset_id,anchor=excluded.anchor,pattern=excluded.pattern,score=excluded.score",
                        (case["case_id"],dataset_id,case["account"],patterns,case.get("score"),case["case_id"]))
            con.execute("delete from case_transactions where case_id=?",(case["case_id"],))
            con.executemany("insert into case_transactions(case_id,transaction_id,role) values(?,?,?)",[(case["case_id"],tid,"trigger") for tid in case["ids"]])
        for m in matches:
            owning=next((c["case_id"] for c in cases if any(x.match_id==m.match_id for x in c["matches"])),None)
            con.execute("insert or replace into rule_matches(match_id,case_id,rule_code,anchor,start_time,end_time,transaction_ids,parameters,observed) values(?,?,?,?,?,?,?,?,?)",
                (m.match_id,owning,m.rule_code,m.anchor_account,str(m.start),str(m.end),json.dumps(m.transaction_ids),json.dumps(m.parameters),json.dumps(m.observed)))
    con.close(); return dataset_id

def write_exports(case_id:str, transactions:pd.DataFrame, narrative:str, directory:Path=Path("exports")) -> Path:
    if len(transactions)>1000:raise ValueError("Evidence pack exceeds 1,000 transaction limit")
    directory.mkdir(parents=True,exist_ok=True); folder=directory/case_id; folder.mkdir(exist_ok=True)
    exported=transactions.copy()
    exported.insert(0,"case_id",case_id)
    exported.to_csv(folder/"transactions.csv",index=False)
    from lxml import etree
    root=etree.Element("MoneyTrailDemonstration",case_id=case_id,notice="Not validated against FMU/goAML; not for filing")
    etree.SubElement(root,"Narrative").text=narrative
    for r in exported.to_dict("records"):
        etree.SubElement(root,"Transaction",id=str(r["transaction_id"]),timestamp=str(r["timestamp"]),amount_pkr=str(r["amount_pkr"]),sender=str(r["sender_account_id"]),receiver=str(r["receiver_account_id"]))
    (folder/"demonstration.xml").write_bytes(etree.tostring(root,pretty_print=True,xml_declaration=True,encoding="UTF-8"))
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, LongTable, TableStyle
    pdf=SimpleDocTemplate(str(folder/"report.pdf"),pagesize=letter,rightMargin=.55*inch,leftMargin=.55*inch,topMargin=.55*inch,bottomMargin=.55*inch)
    styles=getSampleStyleSheet()
    styles.add(ParagraphStyle(name="MoneyTrailTitle",parent=styles["Title"],textColor=colors.HexColor("#142b42"),alignment=TA_LEFT,fontSize=17,leading=21,spaceAfter=8))
    styles.add(ParagraphStyle(name="MoneyTrailBody",parent=styles["BodyText"],fontSize=9,leading=12,spaceAfter=8))
    styles.add(ParagraphStyle(name="MoneyTrailSmall",parent=styles["BodyText"],fontSize=7,leading=9))
    story=[Paragraph(f"MoneyTrail investigation report — {escape(case_id)}",styles["MoneyTrailTitle"]),
           Paragraph("Academic demonstration evidence pack. XML is not validated against FMU/goAML. No STR is filed.",styles["MoneyTrailBody"]),
           Paragraph("Narrative",styles["Heading2"]),Paragraph(escape(narrative),styles["MoneyTrailBody"]),
           Paragraph(f"Evidence transactions: {len(transactions):,}",styles["Heading2"]),Spacer(1,4)]
    columns=["Transaction ID","Timestamp (UTC)","Sender","Receiver","Amount (PKR)"]
    rows=[[Paragraph(f"<b>{name}</b>",styles["MoneyTrailSmall"]) for name in columns]]
    for r in transactions.to_dict("records"):
        timestamp=r.get("timestamp","")
        try:
            timestamp=pd.Timestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S UTC")
        except (TypeError,ValueError,OverflowError):
            timestamp=str(timestamp)
        rows.append([Paragraph(escape(str(r.get("transaction_id",""))),styles["MoneyTrailSmall"]),
                     Paragraph(escape(timestamp),styles["MoneyTrailSmall"]),
                     Paragraph(escape(str(r.get("sender_account_id",""))),styles["MoneyTrailSmall"]),
                     Paragraph(escape(str(r.get("receiver_account_id",""))),styles["MoneyTrailSmall"]),
                     Paragraph(f"{float(r.get('amount_pkr',0)):,.2f}",styles["MoneyTrailSmall"])])
    table=LongTable(rows,colWidths=[1.2*inch,1.45*inch,1.05*inch,1.05*inch,1.05*inch],repeatRows=1,hAlign="LEFT")
    table.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#eaf0f6")),("TEXTCOLOR",(0,0),(-1,0),colors.HexColor("#142b42")),("GRID",(0,0),(-1,-1),.35,colors.HexColor("#cbd5e1")),("VALIGN",(0,0),(-1,-1),"TOP"),("LEFTPADDING",(0,0),(-1,-1),4),("RIGHTPADDING",(0,0),(-1,-1),4),("TOPPADDING",(0,0),(-1,-1),4),("BOTTOMPADDING",(0,0),(-1,-1),4)]))
    story.append(table)
    pdf.build(story)
    (folder/"manifest.json").write_text(json.dumps({"case_id":case_id,"selected":len(transactions),"limit":1000,"xml_officially_validated":False,"automatic_filing":False,"narrative":narrative},indent=2),encoding="utf-8")
    return folder

def check_narrative(text:str,*,accounts:set[str],facts:set[str],rules:set[str],dates:set[str]=frozenset(),times:set[str]=frozenset())->tuple[bool,list[str]]:
    """Check template facts; reject unsupported numeric, account, date, and time tokens."""
    errors=[]
    for account in re.findall(r"\b[A-Z][A-Z0-9_-]*\d+[A-Z0-9_-]*\b",text):
        if account not in accounts and not any(account==r for r in rules): errors.append(f"unsupported account reference: {account}")
    for value in re.findall(r"(?<![A-Za-z0-9])\d[\d,]*(?:\.\d+)?%?(?![A-Za-z0-9])",text):
        normalized=value.rstrip("%").replace(",","")
        allowed={x.rstrip("%").replace(",","") for x in facts}
        if normalized not in allowed: errors.append(f"unsupported numeric value: {value}")
    for value in re.findall(r"\b\d{4}-\d{2}-\d{2}\b",text):
        if value not in dates: errors.append(f"unsupported date: {value}")
    for value in re.findall(r"\b(?:[01]\d|2[0-3]):[0-5]\d\b",text):
        if value not in times: errors.append(f"unsupported time: {value}")
    for value in facts:
        if value not in text: errors.append(f"required case fact missing: {value}")
    return not errors,errors
