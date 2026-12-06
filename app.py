from __future__ import annotations

import json
from pathlib import Path

import networkx as nx
import pandas as pd
import pyarrow as pa
import plotly.graph_objects as go
import streamlit as st

from moneytrail.core import build_cases, check_narrative, detect, evaluate_b0_b3, init_db, load_frame, persist_pipeline, reason_codes, synthetic, temporal_features, train_models, write_exports

st.set_page_config(page_title="MoneyTrail", page_icon="◈", layout="wide")
st.markdown("""
<style>
.stApp{background:#f4f7fb;color:#142b42}.block-container{padding-top:1.25rem}
section[data-testid="stSidebar"]{background:#142b42} section[data-testid="stSidebar"] *{color:#fff}
div[data-testid="stMetric"]{background:#fff;border:1px solid #d8e1ea;border-radius:12px;padding:14px}
[data-testid="stDataFrame"]{border:1px solid #d8e1ea;border-radius:10px}
</style>""", unsafe_allow_html=True)

RULES = ["R1","R2","R3","R4","R5","R6","R7","R8"]
RULE_NAMES = {"R1":"Fan-in","R2":"Fan-out","R3":"Pass-through","R4":"Scatter-gather","R5":"Gather-scatter","R6":"Simple cycle","R7":"Layered chain","R8":"Structuring"}

def process(raw: pd.DataFrame, source: str, ctr_threshold: int = 3_000_000, rates: dict[str, float] | None = None):
    d, audit = load_frame(raw, rates=rates)
    if d.empty:
        reasons = []
        if audit.get("missing_fields"):
            reasons.append("missing columns: " + ", ".join(audit["missing_fields"]))
        if audit.get("unsupported_currency_rows"):
            currencies = ", ".join(audit.get("unsupported_currencies", [])) or "blank currency"
            reasons.append(f"{audit['unsupported_currency_rows']} row(s) need a configured PKR rate ({currencies})")
        if audit.get("invalid_amount_rows"):
            reasons.append(f"invalid amount rows: {audit['invalid_amount_rows']}")
        if audit.get("invalid_timestamp_rows"):
            reasons.append(f"invalid timestamp rows: {audit['invalid_timestamp_rows']}")
        detail = "; ".join(reasons) or "no rows met the required transaction schema"
        raise ValueError(f"No valid transactions were accepted ({detail}). Correct the file and try again.")
    matches, graph = detect(d, ctr_threshold=ctr_threshold, rates=rates)
    features = temporal_features(d)
    model_info = None
    try:
        if d.laundering_label.notna().sum() >= 20 and d.laundering_label.dropna().nunique() == 2:
            model_info = train_models(d, features)
    except Exception as exc:
        model_info = {"error": str(exc)}
    if model_info and "models" in model_info:
        model_info["evaluation"] = evaluate_b0_b3(d, features, matches, model_info)
    cases = build_cases(d, matches)
    for case in cases: case["reasons"] = []
    if model_info and "models" in model_info:
        b3 = model_info["models"]["B3"]
        for case in cases:
            s = b3["scores"].reindex(case["ids"]).dropna()
            if len(s):
                best = str(s.idxmax()); case["score"] = float(s.max())
                try: case["reasons"] = reason_codes(model_info, features, best)
                except Exception: case["reasons"] = []
    cases.sort(key=lambda c: (c["score"] if c["score"] is not None else 0, c["amount"]), reverse=True)
    persist_pipeline(d,matches,cases,source)
    if cases:
        conn = init_db()
        case_ids = [case["case_id"] for case in cases]
        placeholders = ",".join("?" for _ in case_ids)
        rows = conn.execute(
            f"select case_id,status from cases where case_id in ({placeholders})", case_ids
        ).fetchall()
        statuses = dict(rows)
        notes = conn.execute(
            f"select d.case_id,d.note from decisions d join (select case_id,max(decision_id) as id from decisions where case_id in ({placeholders}) group by case_id) latest on latest.id=d.decision_id",
            case_ids,
        ).fetchall()
        latest_notes = dict(notes)
        conn.close()
        for case in cases:
            case["status"] = statuses.get(case["case_id"], "New")
            case["note"] = latest_notes.get(case["case_id"], "") or ""
    return d, audit, matches, graph, features, model_info, cases

def graph_plot(ev: pd.DataFrame):
    graph = nx.MultiDiGraph()
    for row in ev.to_dict("records"):
        graph.add_edge(row["sender_account_id"], row["receiver_account_id"], key=str(row["transaction_id"]), **row)
    pos = nx.spring_layout(nx.Graph(graph), seed=42)
    edge_x, edge_y = [], []
    annotations=[]
    for u, v in graph.edges():
        edge_x += [pos[u][0], pos[v][0], None]
        edge_y += [pos[u][1], pos[v][1], None]
        annotations.append({"x":pos[v][0],"y":pos[v][1],"ax":pos[u][0],"ay":pos[u][1],"xref":"x","yref":"y","axref":"x","ayref":"y","showarrow":True,"arrowhead":2,"arrowsize":1,"arrowwidth":1,"arrowcolor":"#c94f1d"})
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=edge_x, y=edge_y, mode="lines", line={"color":"#c94f1d","width":1.4}, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=[pos[n][0] for n in graph], y=[pos[n][1] for n in graph], mode="markers+text",
        text=list(graph.nodes), textposition="top center", marker={"size":18,"color":"#0f766e"},
        customdata=list(graph.nodes), hovertemplate="Account %{customdata}<extra></extra>"))
    fig.update_layout(height=460, margin={"l":10,"r":10,"t":10,"b":10}, showlegend=False, paper_bgcolor="white", plot_bgcolor="white",
        xaxis={"visible":False}, yaxis={"visible":False},annotations=annotations)
    return fig

def risk_band(score):
    if score is None or pd.isna(score): return "Rules only"
    if score >= .75: return "High"
    if score >= .40: return "Elevated"
    return "Monitor"

def parse_rates(text: str) -> dict[str, float]:
    rates = {}
    for item in text.split(","):
        if not item.strip(): continue
        if "=" not in item: raise ValueError(f"Use CURRENCY=PKR_RATE syntax; invalid entry: {item.strip()}")
        currency, value = item.split("=", 1)
        currency, rate = currency.strip().upper(), float(value.strip())
        if not currency or currency == "PKR" or not pd.notna(rate) or rate <= 0:
            raise ValueError(f"Invalid conversion rate entry: {item.strip()}")
        rates[currency] = rate
    return rates

def render_audit(audit: dict):
    st.markdown("#### Validation summary")
    cols = st.columns(4)
    cols[0].metric("Rows received", audit["input"])
    cols[1].metric("Accepted", audit["accepted"])
    cols[2].metric("Rejected", audit["rejected"])
    cols[3].metric("Exact duplicates", audit["duplicates"])
    details = []
    if audit.get("missing_fields"): details.append("Missing required columns: " + ", ".join(audit["missing_fields"]))
    if audit.get("missing_required_rows"): details.append(f"Rows with missing required values: {audit['missing_required_rows']}")
    if audit.get("invalid_amount_rows"): details.append(f"Invalid, non-finite, or non-positive amounts: {audit['invalid_amount_rows']}")
    if audit.get("invalid_timestamp_rows"): details.append(f"Missing or unparseable timestamps: {audit['invalid_timestamp_rows']}")
    if audit.get("unsupported_currency_rows"):
        names = ", ".join(audit.get("unsupported_currencies", [])) or "blank currency"
        details.append(f"Rows without configured PKR rates ({names}): {audit['unsupported_currency_rows']}")
    if audit.get("conflicts"): details.append(f"Conflicting transaction IDs removed: {audit['conflicts']}")
    if details:
        with st.expander("Validation details", expanded=audit["rejected"] > 0):
            for detail in details: st.write("- " + detail)
    if audit["rejected"]: st.warning(f"Accepted {audit['accepted']:,} of {audit['input']:,} rows; {audit['rejected']:,} were rejected. Review Validation details.")
    else: st.success(f"All {audit['accepted']:,} transaction rows passed validation.")

def overview_dashboard(d, audit, matches, model, cases):
    render_audit(audit)
    closed = {"Confirmed", "False positive", "Dismissed"}
    k = st.columns(4)
    k[0].metric("Transactions", f"{len(d):,}")
    k[1].metric("Open investigations", sum(c.get("status", "New") not in closed for c in cases))
    k[2].metric("Rule alerts", f"{len(matches):,}")
    k[3].metric("High risk cases", sum(risk_band(c.get("score")) == "High" for c in cases))
    patterns = sorted({m.rule_code for c in cases for m in c["matches"]})
    selected = st.selectbox("Filter cases by pattern", ["All patterns", *patterns], key="overview-pattern")
    shown = [c for c in cases if selected == "All patterns" or selected in {m.rule_code for m in c["matches"]}]
    left, right = st.columns(2)
    with left:
        st.markdown("#### Risk distribution")
        if any(c.get("score") is not None for c in cases):
            bands = ["High", "Elevated", "Monitor"]
            counts = [sum(risk_band(c.get("score")) == band for c in shown) for band in bands]
            fig = go.Figure(go.Bar(x=bands, y=counts, marker_color=["#b42318", "#c98916", "#0f766e"]))
            fig.update_layout(height=280, margin={"l": 10, "r": 10, "t": 10, "b": 10}, yaxis_title="Cases")
            st.plotly_chart(fig, width="stretch")
            st.caption("Ranking bands support triage; they are not findings of money laundering.")
        else: st.info("No compatible model score is available. Cases use rules-only ranking.")
    with right:
        st.markdown("#### Rule alerts by typology")
        counts = pd.Series({f"{r} {['Fan-in','Fan-out','Pass-through','Scatter-gather','Gather-scatter','Simple cycle','Layered chain','Structuring'][i]}": sum(m.rule_code == r for m in matches) for i, r in enumerate(RULES)})
        fig = go.Figure(go.Bar(x=counts.values, y=counts.index, orientation="h", marker_color="#0f766e"))
        fig.update_layout(height=280, margin={"l": 10, "r": 10, "t": 10, "b": 10}, xaxis_title="Rule matches")
        st.plotly_chart(fig, width="stretch")
    st.markdown("#### Investigation queue snapshot")
    st.dataframe(pd.DataFrame([{"Case": c["case_id"], "Account": c["account"], "Risk": risk_band(c.get("score")), "Patterns": ", ".join(sorted({m.rule_code for m in c["matches"]})), "Status": c.get("status", "New")} for c in shown[:8]]), width="stretch", hide_index=True)
    st.markdown("#### Recent transaction activity")
    recent = d.sort_values("timestamp", ascending=False).head(8)[["transaction_id", "timestamp", "sender_account_id", "receiver_account_id", "amount_pkr", "currency"]]
    recent = recent.rename(columns={"transaction_id": "Transaction", "timestamp": "Timestamp (UTC)", "sender_account_id": "From account", "receiver_account_id": "To account", "amount_pkr": "Amount (PKR)", "currency": "Currency"})
    st.dataframe(recent, width="stretch", hide_index=True)
    if model and "error" in model: st.warning("ML ranking is unavailable: " + model["error"])
    elif model and "models" in model: st.caption(f"Synthetic temporal test split: B3 PR-AUC {model['models']['B3']['pr_auc']:.3f} when measurable; demonstration only.")

def main():
    with st.sidebar:
        st.title("MoneyTrail")
        st.caption("Financial intelligence workbench")
        page = st.radio("Workspace", ["Overview", "Data Center", "Transaction Explorer", "Detection Engine", "Investigation Queue", "Graph Analytics", "Reports & Exports", "Model Evaluation", "Settings"], key="workspace_page")
        st.caption("Synthetic/public data only")
    st.title(page)
    st.caption("Explainable graph analytics for AML investigation | local prototype")
    if "pipeline" not in st.session_state: st.session_state.pipeline = None
    if "ctr_threshold" not in st.session_state: st.session_state.ctr_threshold = 3_000_000
    if "fx_rates" not in st.session_state:
        conn=init_db(); row=conn.execute("select value from config where config_key='fx_rates'").fetchone(); conn.close()
        st.session_state.fx_rates=json.loads(row[0]) if row else {}
    if page == "Overview":
        if not st.session_state.pipeline:
            st.markdown("### Investigate suspicious transaction networks")
            st.write("Load transaction data, run eight explainable graph rules, review evidence, record an analyst decision, and export a demonstration evidence pack.")
            if st.button("Generate seeded A17 demonstration", type="primary", width="stretch"):
                st.session_state.pipeline=process(synthetic(42,True),"A17 synthetic demo",st.session_state.ctr_threshold,st.session_state.fx_rates)
                st.rerun()
            st.info("Start with the seeded synthetic dataset, or use Data Center to upload CSV or Parquet data.")
        else:
            d,audit,matches,graph,features,model,cases=st.session_state.pipeline
            overview_dashboard(d,audit,matches,model,cases)
    elif page == "Data Center":
        st.subheader("Load transaction data")
        st.write("CSV and Parquet files require transaction ID, timestamp, sender, receiver, amount, currency, and payment format. Common AMLworld field names are mapped.")
        uploaded=st.file_uploader("Choose a transaction CSV or Parquet file",type=("csv","parquet"),key="transaction_upload")
        if uploaded is not None and st.button("Validate and process upload",type="primary"):
            # A failed replacement upload must not leave the prior dataset
            # looking like the newly uploaded file was accepted.
            st.session_state.pipeline=None
            try:
                raw=pd.read_parquet(uploaded) if uploaded.name.lower().endswith(".parquet") else pd.read_csv(uploaded)
                st.session_state.pipeline=process(raw,uploaded.name,st.session_state.ctr_threshold,st.session_state.fx_rates)
            except ValueError as exc:
                st.error(str(exc))
            except (pd.errors.ParserError,UnicodeDecodeError,OSError,ImportError,pa.ArrowException) as exc:
                st.error(f"Could not read {uploaded.name}: {exc}")
                st.caption("Check that the file is a valid UTF-8 CSV or Parquet file, then upload it again.")
        if st.button("Generate seeded A17 demo"):
            st.session_state.pipeline=process(synthetic(42,True),"A17 synthetic demo",st.session_state.ctr_threshold,st.session_state.fx_rates)
        if st.session_state.pipeline:
            d,audit,matches,graph,features,model,cases=st.session_state.pipeline
            render_audit(audit)
            st.markdown("#### Accepted transaction preview")
            st.dataframe(d.drop(columns=["sender_key","receiver_key"],errors="ignore").head(100),width="stretch",hide_index=True,height=360)
            st.caption(f"Showing up to 100 of {len(d):,} accepted rows. Unknown currencies need explicit PKR rates in Settings.")
        else:
            st.info("No transaction dataset is loaded. Upload a CSV or Parquet file, or generate the seeded A17 demonstration.")
    if page == "Transaction Explorer":
        if not st.session_state.pipeline:
            st.info("Load or generate a dataset in Data Center first.")
        else:
            d=st.session_state.pipeline[0]
            query=st.text_input("Search transaction ID, account, bank, or payment format")
            view=d
            if query: view=d[d.astype(str).apply(lambda col: col.str.contains(query,case=False,na=False,regex=False)).any(axis=1)]
            st.caption(f"Showing {len(view):,} of {len(d):,} transactions")
            st.dataframe(view.drop(columns=["sender_key","receiver_key"],errors="ignore"),width="stretch",hide_index=True,height=520)
    if page == "Detection Engine":
        st.subheader("Detection configuration")
        descriptions={"R1":"Fan-in: at least 8 distinct senders pay one account in 48 hours.","R2":"Fan-out: one account pays at least 8 distinct receivers in 48 hours.","R3":"Pass-through: forward at least 90% after the final receipt and within 6 hours.","R4":"Scatter-gather: one source reaches at least 3 intermediaries that pay a common receiver in 48 hours.","R5":"Gather-scatter: at least 3 senders and receivers, with at least 80% forwarded in 48 hours.","R6":"Simple cycle: a time-ordered closed path of up to 6 transfers within 7 days.","R7":"Layered chain: at least 3 hops, each within 24 hours and retaining at least 80%.","R8":"Structuring: at least 3 cash transfers in 7 days, each from 0.8T up to but not including T."}
        for code in RULES: st.markdown(f"**{code} - {descriptions[code].split(':')[0]}:** {descriptions[code].split(':',1)[1].strip()}")
        st.number_input("CTR structuring threshold T (PKR)",min_value=100000,max_value=10000000,step=100000,key="ctr_threshold")
        if st.button("Run detection with current T",type="primary"):
            if not st.session_state.pipeline: st.warning("Load transactions in Data Center first.")
            else:
                old=st.session_state.pipeline
                st.session_state.pipeline=process(old[0],"Current run",int(st.session_state.ctr_threshold),st.session_state.fx_rates)
                st.success(f"Detection completed: {len(st.session_state.pipeline[2])} rule matches.")
        if st.session_state.pipeline:
            matches=st.session_state.pipeline[2]
            st.dataframe(pd.DataFrame([{"Rule":r,"Typology":descriptions[r].split(':')[0],"Matches":sum(m.rule_code==r for m in matches)} for r in RULES]),width="stretch",hide_index=True)
            st.caption("Open a case to inspect matched transaction IDs, anchor, time window, parameters, and observed values.")
        else: st.info("Load a dataset before running detection. Monetary thresholds use PKR-normalized values.")
    if page == "Investigation Queue":
        if not st.session_state.pipeline:
            st.info("Generate the A17 demo or upload transactions in Data Center to populate the queue.")
        else:
            d,audit,matches,graph,features,model,cases=st.session_state.pipeline
            if not cases: st.success("No rule matches were found. Review validation details if this is unexpected.")
            else:
                patterns=sorted({m.rule_code for c in cases for m in c["matches"]})
                c1,c2=st.columns(2)
                selected=c1.multiselect("Filter by pattern",patterns,default=patterns)
                status_filter=c2.selectbox("Filter by status",["All statuses","New","In Review","Confirmed","False positive","Dismissed","Escalated"])
                search=st.text_input("Search case ID, account, or rule")
                sort=st.selectbox("Sort cases by",["Highest model score","Largest gross flow","Most transactions","Newest case"])
                floor=st.slider("Minimum model score",0.0,1.0,0.0,0.05,disabled=not any(c.get("score") is not None for c in cases))
                filtered=[]
                for case in cases:
                    found={m.rule_code for m in case["matches"]}
                    if selected and not found.intersection(selected): continue
                    if status_filter!="All statuses" and case.get("status","New")!=status_filter: continue
                    if case.get("score") is not None and case["score"]<floor: continue
                    if search and search.lower() not in " ".join([case["case_id"],case["account"],*found]).lower(): continue
                    filtered.append(case)
                keys={"Highest model score":lambda c:(c.get("score") if c.get("score") is not None else -1,c["amount"]),"Largest gross flow":lambda c:c["amount"],"Most transactions":lambda c:len(c["ids"]),"Newest case":lambda c:c["end"]}
                filtered.sort(key=keys[sort],reverse=True)
                table=pd.DataFrame([{"Case":c["case_id"],"Account":c["account"],"Risk":risk_band(c.get("score")),"Patterns":", ".join(sorted({m.rule_code for m in c["matches"]})),"Status":c.get("status","New"),"Score":round(c["score"],3) if c.get("score") is not None else "Rules only","Gross flow (PKR)":f"{c['amount']:,.0f}","Transactions":len(c["ids"])} for c in filtered])
                st.caption(f"{len(filtered)} of {len(cases)} cases | ranking scores support triage; rule evidence remains visible")
                st.dataframe(table,width="stretch",hide_index=True)
                if not filtered: st.info("No cases match these filters. Clear search or widen the filters.")
                else:
                    case_id=st.selectbox("Open investigation",[c["case_id"] for c in filtered],key="open_case")
                    case=next(c for c in filtered if c["case_id"]==case_id); ev=case["evidence"]
                    st.subheader(f"{case_id} | {case['account']}")
                    a,b,c,e=st.columns(4)
                    a.metric("Model risk score",f"{case['score']:.3f}" if case.get("score") is not None else "Unavailable")
                    b.metric("Risk band",risk_band(case.get("score")))
                    c.metric("Evidence transfers",len(ev))
                    e.metric("Gross evidence flow (PKR)",f"{case['amount']:,.0f}")
                    if case.get("score") is not None: st.caption("Risk bands are ranking aids, not findings of money laundering.")
                    min_time=ev.timestamp.min().to_pydatetime(); max_time=ev.timestamp.max().to_pydatetime()
                    time_range=st.slider("Evidence time window (UTC)",min_value=min_time,max_value=max_time,value=(min_time,max_time),key=f"time-{case_id}") if min_time<max_time else (min_time,max_time)
                    visible=ev[(ev.timestamp>=pd.Timestamp(time_range[0]))&(ev.timestamp<=pd.Timestamp(time_range[1]))]
                    gcol,rcol=st.columns([1.35,1])
                    with gcol:
                        st.markdown("#### Transaction network")
                        st.caption("Arrows show transfer direction. Hover a node for its account alias.")
                        st.plotly_chart(graph_plot(visible),width="stretch",key=f"case-graph-{case_id}")
                    with rcol:
                        st.markdown("#### Rule evidence")
                        for match in case["matches"]:
                            st.markdown(f"**{match.rule_code} - {RULE_NAMES[match.rule_code]}** | {len(match.transaction_ids)} transfers")
                            st.caption(f"Anchor {match.anchor_account}; {match.start} to {match.end} UTC; observed {json.dumps(match.observed,sort_keys=True)}")
                            with st.expander(f"View {match.rule_code} evidence transaction IDs"): st.code("\n".join(match.transaction_ids))
                        st.markdown("#### TreeSHAP contributions")
                        if case.get("reasons"): st.dataframe(pd.DataFrame(case["reasons"]),width="stretch",hide_index=True)
                        elif case.get("score") is None: st.info("No compatible model; case is ranked using rule evidence only.")
                        else: st.info("TreeSHAP unavailable; no feature contributions are fabricated.")
                    incoming=float(ev.loc[ev.receiver_account_id.eq(case["account"]),"amount_pkr"].sum())
                    outgoing=float(ev.loc[ev.sender_account_id.eq(case["account"]),"amount_pkr"].sum())
                    ratio=outgoing/incoming if incoming else 0.0
                    rules=sorted({m.rule_code for m in case["matches"]})
                    draft=(f"Synthetic account {case['account']} is linked to {len(ev)} transactions with gross evidence flow PKR {case['amount']:,.0f}. "
                        f"Incoming PKR {incoming:,.0f}; outgoing PKR {outgoing:,.0f}; forwarding ratio {ratio:.1%}. Matched rules: {', '.join(rules)}.")
                    st.markdown("#### Draft narrative")
                    narrative=st.text_area("Review and edit the evidence-based draft",draft,key=f"narrative-{case_id}",height=120)
                    facts={f"{case['amount']:,.0f}",f"{incoming:,.0f}",f"{outgoing:,.0f}",f"{ratio:.1%}",str(len(ev))}
                    checked,errors=check_narrative(narrative,accounts={case["account"]},facts=facts,rules=set(rules))
                    if checked: st.success("Fact-check passed. Values and identifiers match this case evidence.")
                    else: st.error("Fact-check failed. Correct unsupported or missing facts before export.")
                    if errors: st.caption(" | ".join(errors))
                    st.markdown("#### Evidence transactions")
                    shown=visible[["transaction_id","timestamp","sender_account_id","receiver_account_id","amount","currency","amount_pkr","payment_format"]].rename(columns={"transaction_id":"Transaction ID","timestamp":"Timestamp (UTC)","sender_account_id":"From account","receiver_account_id":"To account","amount":"Source amount","currency":"Currency","amount_pkr":"Amount (PKR)","payment_format":"Type"})
                    st.dataframe(shown,width="stretch",hide_index=True,height=360)
                    choices=["New","In Review","Confirmed","False positive","Dismissed","Escalated"]
                    prev=case.get("status","New"); index=choices.index(prev) if prev in choices else 0
                    status=st.selectbox("Analyst decision / case status",choices,index=index,key=f"status-{case_id}")
                    note=st.text_area("Investigation notes",value=case.get("note",""),key=f"note-{case_id}",height=90)
                    if st.button("Save decision and notes",key=f"save-{case_id}"):
                        conn=init_db()
                        with conn:
                            conn.execute("update cases set status=? where case_id=?",(status,case_id))
                            conn.execute("insert into decisions(case_id,decision,note) values(?,?,?)",(case_id,status,note))
                        conn.close(); case["status"],case["note"]=status,note
                        st.success(f"Saved status '{status}' and investigation notes for {case_id}.")
                    if st.button("Build evidence pack",disabled=not checked,key=f"build-pack-{case_id}"):
                        folder=write_exports(case_id,ev,narrative)
                        import zipfile
                        archive=Path("exports")/f"{case_id}.zip"
                        with zipfile.ZipFile(archive,"w") as pack:
                            for item in folder.iterdir(): pack.write(item,item.name)
                        st.session_state[f"export-folder-{case_id}"]=str(folder)
                        st.session_state[f"export-archive-{case_id}"]=str(archive)
                        st.success("Evidence pack prepared. The XML is demonstration-only.")
                    path=st.session_state.get(f"export-folder-{case_id}")
                    if path and Path(path).exists():
                        folder=Path(path); cols=st.columns(4)
                        cols[0].download_button("Download CSV",(folder/"transactions.csv").read_bytes(),file_name=f"{case_id}-transactions.csv",mime="text/csv")
                        cols[1].download_button("Download PDF",(folder/"report.pdf").read_bytes(),file_name=f"{case_id}-report.pdf",mime="application/pdf")
                        cols[2].download_button("Download XML demo",(folder/"demonstration.xml").read_bytes(),file_name=f"{case_id}-demonstration.xml",mime="application/xml")
                        archive=Path(st.session_state[f"export-archive-{case_id}"])
                        cols[3].download_button("Download all files (ZIP)",archive.read_bytes(),file_name=archive.name,mime="application/zip")
                        st.caption("XML is not validated against FMU/goAML; this app never files STRs.")
    if page == "Graph Analytics":
        if not st.session_state.pipeline: st.info("Load a dataset in Data Center to explore its transaction network.")
        else:
            d=st.session_state.pipeline[0]
            accounts=sorted(set(d.sender_account_id.astype(str))|set(d.receiver_account_id.astype(str)))
            selected=st.selectbox("Account",accounts,key="graph-account")
            neighborhood=d[d.sender_account_id.astype(str).eq(selected)|d.receiver_account_id.astype(str).eq(selected)]
            st.caption(f"{len(neighborhood)} transfers touch {selected}; demo account aliases are synthetic.")
            st.plotly_chart(graph_plot(neighborhood),width="stretch",key="account-graph")
            st.dataframe(neighborhood.drop(columns=["sender_key","receiver_key"],errors="ignore"),width="stretch",hide_index=True)
    if page == "Reports & Exports":
        st.subheader("Generated evidence packs")
        root=Path("exports"); archives=sorted(root.glob("CASE-*.zip")) if root.exists() else []
        if not archives: st.info("No packs yet. Build one from an investigation after its narrative passes validation.")
        for archive in archives:
            with st.container(border=True):
                st.markdown(f"**{archive.stem}**"); folder=root/archive.stem
                if folder.exists():
                    st.caption("Files: "+", ".join(x.name for x in folder.iterdir()))
                    cols=st.columns(4)
                    for col,name,label,mime in zip(cols,["transactions.csv","report.pdf","demonstration.xml"],["CSV","PDF","XML demo"],["text/csv","application/pdf","application/xml"]):
                        if (folder/name).exists(): col.download_button(f"Download {label}",(folder/name).read_bytes(),file_name=f"{archive.stem}-{name}",mime=mime,key=f"report-{archive.stem}-{label}")
                    cols[3].download_button("Download all files (ZIP)",archive.read_bytes(),file_name=archive.name,mime="application/zip",key=f"report-{archive.stem}-zip")
        st.caption("Evidence packs are capped at 1,000 transactions. XML is a demo, not an official submission.")
    if page == "Model Evaluation":
        if not st.session_state.pipeline:
            st.info("Load labeled data to train and compare B2/B3. Unlabeled uploads are not assumed to be clean.")
        else:
            model=st.session_state.pipeline[5]
            if model and "models" in model:
                st.markdown("#### Temporal split and held-out synthetic metrics")
                split=model["splits"]
                st.write({"train rows":split["train"],"validation rows":split["validation"],"test rows":split["test"],"B2 PR-AUC":model["models"]["B2"]["pr_auc"],"B3 PR-AUC":model["models"]["B3"]["pr_auc"]})
                evaluation=model.get("evaluation",{})
                if evaluation.get("rows"):
                    st.caption(evaluation["status"]+f" | {evaluation['positive_test_count']} labeled positives")
                    table=pd.DataFrame(evaluation["rows"]); st.dataframe(table,width="stretch",hide_index=True)
                    chart=table.dropna(subset=["pr_auc"]).set_index("model")[["pr_auc"]]
                    if len(chart): st.bar_chart(chart,width="stretch")
                    st.info("Metrics are from the seeded synthetic sample. H1-H4 remain hypotheses; real-world effectiveness is not established.")
                else: st.info(evaluation.get("status","Evaluation unavailable; no metrics are fabricated."))
            elif model and "error" in model: st.warning("Model training was unavailable: "+model["error"])
            else: st.info("Not enough known labels to train an evaluation model. Rule-based results remain available.")
    if page == "Settings":
        st.markdown("#### Detection and currency configuration")
        st.number_input("Default CTR structuring threshold T (PKR)",min_value=100000,max_value=10000000,step=100000,key="ctr_threshold")
        rate_text=st.text_input("Foreign-exchange rates to PKR",value=", ".join(f"{k}={v:g}" for k,v in sorted(st.session_state.fx_rates.items())),help="Example: USD=280, EUR=300. Unknown currencies are rejected unless a rate is configured.")
        if st.button("Save local settings",type="primary"):
            try:
                rates=parse_rates(rate_text); st.session_state.fx_rates=rates
                conn=init_db()
                with conn:
                    conn.execute("insert into config(config_key,value) values('fx_rates',?) on conflict(config_key) do update set value=excluded.value",(json.dumps(rates,sort_keys=True),))
                    conn.execute("insert into config(config_key,value) values('ctr_threshold',?) on conflict(config_key) do update set value=excluded.value",(str(st.session_state.ctr_threshold),))
                conn.close(); st.success("Settings saved locally. New uploads will use these explicit currency rates.")
            except ValueError as exc: st.error(str(exc))
        st.markdown("#### Privacy and export notices")
        st.write("Account keys use HMAC pseudonymization. Use synthetic or approved public data in this local prototype.")
        st.write("Evidence packs are limited to 1,000 transfers. Demonstration XML is not validated against FMU/goAML. The app never files STRs.")
        st.caption("The default threshold is PKR 3,000,000. Historical dates do not automatically select the older PKR 2,000,000 profile.")

if __name__=="__main__": main()

