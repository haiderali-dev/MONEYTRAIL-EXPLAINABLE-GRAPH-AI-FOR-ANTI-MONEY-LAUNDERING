import pandas as pd
import pytest

from moneytrail.core import build_cases, check_narrative, detect, load_frame, synthetic
from moneytrail.core import init_db, persist_pipeline, write_exports, temporal_features, train_models, evaluate_b0_b3, reason_codes
import sqlite3


def frame(rows):
    return pd.DataFrame([{"transaction_id":f"t{i}","timestamp":pd.Timestamp(t,tz="UTC"),
        "sender_account_id":s,"receiver_account_id":r,"sender_bank":"B1","receiver_bank":"B2",
        "amount":a,"currency":"PKR","payment_format":fmt,"laundering_label":label}
        for i,(t,s,r,a,fmt,label) in enumerate(rows)])

def has(d, rule): return any(x.rule_code==rule for x in detect(d)[0])

def test_a17_contract():
    d,audit=load_frame(synthetic(42,True)); matches,_=detect(d)
    case=[m for m in matches if m.anchor_account=="A17" and m.rule_code=="R3"]
    assert len(d[d.transaction_id.str.startswith("A17-IN")])==23
    assert d[d.receiver_account_id.eq("A17")].amount_pkr.sum()==1_461_000
    assert d[d.receiver_account_id.eq("A17")].sender_account_id.nunique()==23
    assert d[d.receiver_account_id.eq("A17")].sender_bank.nunique()==6
    assert d[d.sender_account_id.eq("A17")].amount_pkr.sum()==1_372_000
    assert d[d.sender_account_id.eq("A17")].receiver_account_id.nunique()==3
    assert any(m.rule_code=="R1" and m.anchor_account=="A17" for m in matches)
    assert case and len(case[0].transaction_ids)==26
    cases=build_cases(d,matches)
    a17_case=next(c for c in cases if c["account"]=="A17")
    assert len(a17_case["ids"])==26
    assert {m.rule_code for m in a17_case["matches"]}>={"R1","R3"}
    assert sum(m.rule_code=="R1" for m in matches if m.anchor_account=="A17")==1

@pytest.mark.parametrize("n,expected",[(8,True),(7,False)])
def test_r1_distinct_senders(n,expected):
    d=frame([(f"2026-01-01T00:{i:02}:00","S"+str(i),"H",100,"TRANSFER",0) for i in range(n)])
    assert has(d,"R1")==expected

@pytest.mark.parametrize("n,expected",[(8,True),(7,False)])
def test_r2_distinct_receivers(n,expected):
    d=frame([(f"2026-01-01T00:{i:02}:00","H","R"+str(i),100,"TRANSFER",0) for i in range(n)])
    assert has(d,"R2")==expected

def test_r3_inclusive_ratio_and_negative():
    good=frame([("2026-01-01T00:00:00","S","H",1000,"TRANSFER",0),("2026-01-01T00:30:00","H","D",900,"TRANSFER",0)])
    bad=frame([("2026-01-01T00:00:00","S","H",1000,"TRANSFER",0),("2026-01-01T00:30:00","H","D",899,"TRANSFER",0)])
    assert has(good,"R3"); assert not has(bad,"R3")

def test_r4_common_sink_and_negative():
    rows=[]
    for i in range(3): rows.extend([(f"2026-01-01T00:0{i}:00","S",f"M{i}",100,"TRANSFER",0),(f"2026-01-01T01:0{i}:00",f"M{i}","D",90,"TRANSFER",0)])
    assert has(frame(rows),"R4")
    assert not has(frame(rows[:4]),"R4")

def test_r5_exact_eighty_percent():
    rows=[(f"2026-01-01T00:0{i}:00",f"S{i}","H",100,"TRANSFER",0) for i in range(3)]
    rows += [(f"2026-01-01T01:0{i}:00","H",f"D{i}",80,"TRANSFER",0) for i in range(3)]
    assert has(frame(rows),"R5")
    rows[-1]=("2026-01-01T01:02:00","H","D2",79,"TRANSFER",0)
    assert not has(frame(rows),"R5")

def test_r6_cycle_and_open_path():
    assert has(frame([("2026-01-01T00:00:00","A","B",100,"TRANSFER",0),("2026-01-01T01:00:00","B","A",90,"TRANSFER",0)]),"R6")
    assert not has(frame([("2026-01-01T00:00:00","A","B",100,"TRANSFER",0),("2026-01-01T01:00:00","B","C",90,"TRANSFER",0)]),"R6")

def test_r7_three_hops_at_eighty_percent():
    good=frame([("2026-01-01T00:00:00","A","B",100,"TRANSFER",0),("2026-01-01T01:00:00","B","C",80,"TRANSFER",0),("2026-01-01T02:00:00","C","D",64,"TRANSFER",0)])
    bad=frame([("2026-01-01T00:00:00","A","B",100,"TRANSFER",0),("2026-01-01T01:00:00","B","C",80,"TRANSFER",0),("2026-01-01T02:00:00","C","D",63,"TRANSFER",0)])
    assert has(good,"R7"); assert not has(bad,"R7")

def test_r8_bounds_cash_only():
    good=frame([(f"2026-01-01T00:0{i}:00","A","D",2400000,"CASH_DEPOSIT",0) for i in range(3)])
    at_t=frame([(f"2026-01-01T00:0{i}:00","A","D",3000000,"CASH_DEPOSIT",0) for i in range(3)])
    transfer=frame([(f"2026-01-01T00:0{i}:00","A","D",2500000,"TRANSFER",0) for i in range(3)])
    assert has(good,"R8"); assert not has(at_t,"R8"); assert not has(transfer,"R8")

def test_currency_normalization_contract():
    pkr=frame([("2026-01-01T00:00:00","A","B",100,"TRANSFER",0)])
    assert detect(pkr)[1].get_edge_data("A","B")["t0"]["amount_pkr"]==100
    usd=pkr.assign(currency="USD")
    with pytest.raises(ValueError,match="conversion rate"):
        detect(usd)
    assert detect(usd,rates={"USD":280})[1].get_edge_data("A","B")["t0"]["amount_pkr"]==28000
    assert detect(usd.assign(amount_pkr=27500))[1].get_edge_data("A","B")["t0"]["amount_pkr"]==27500

def test_empty_upload_returns_canonical_frame_and_audit():
    required = ["transaction_id", "timestamp", "sender_account_id", "receiver_account_id", "amount", "currency", "payment_format"]
    data, audit = load_frame(pd.DataFrame(columns=required))
    assert data.empty
    assert {"amount_pkr", "sender_key", "receiver_key"}.issubset(data.columns)
    assert audit["input"] == audit["accepted"] == 0
    assert audit["missing_fields"] == []

def test_amlworld_columns_without_transaction_id_are_mapped_deterministically():
    source = pd.DataFrame([
        {"Timestamp": "2026-01-01T00:00:00", "From Account": "S1", "To Account": "R1",
         "From Bank": "BANK-A", "To Bank": "BANK-B", "Amount Paid": 1250,
         "Payment Currency": "PKR", "Payment Format": "TRANSFER"},
        {"Timestamp": "2026-01-01T00:01:00", "From Account": "S2", "To Account": "R1",
         "From Bank": "BANK-C", "To Bank": "BANK-B", "Amount Paid": 750,
         "Payment Currency": "PKR", "Payment Format": "TRANSFER"},
    ])
    first, audit = load_frame(source)
    second, _ = load_frame(source)
    assert audit["accepted"] == 2
    assert first.transaction_id.equals(second.transaction_id)
    assert first.transaction_id.str.startswith("SRC-").all()
    assert first.amount_pkr.tolist() == [1250.0, 750.0]
    assert first.sender_bank.tolist() == ["BANK-A", "BANK-C"]

@pytest.mark.parametrize("rule,inside,outside", [
    ("R1", "2026-01-03T00:00:00", "2026-01-03T00:00:01"),
    ("R2", "2026-01-03T00:00:00", "2026-01-03T00:00:01"),
])
def test_fanin_fanout_48_hour_boundary(rule, inside, outside):
    rows = []
    if rule == "R1":
        rows = [("2026-01-01T00:00:00",f"S{i}","H",100,"TRANSFER",0) for i in range(7)]
        rows += [(inside,"S7","H",100,"TRANSFER",0)]
        assert has(frame(rows), rule)
        rows[-1] = (outside,"S7","H",100,"TRANSFER",0)
    else:
        rows = [("2026-01-01T00:00:00","H",f"D{i}",100,"TRANSFER",0) for i in range(7)]
        rows += [(inside,"H","D7",100,"TRANSFER",0)]
        assert has(frame(rows), rule)
        rows[-1] = (outside,"H","D7",100,"TRANSFER",0)
    assert not has(frame(rows), rule)

def test_r3_forwarding_six_hour_boundary():
    assert has(frame([("2026-01-01T00:00:00","S","H",1000,"TRANSFER",0),
                      ("2026-01-01T06:00:00","H","D",900,"TRANSFER",0)]), "R3")
    assert not has(frame([("2026-01-01T00:00:00","S","H",1000,"TRANSFER",0),
                          ("2026-01-01T06:00:01","H","D",900,"TRANSFER",0)]), "R3")

def test_r3_complete_48_hour_evidence_boundary():
    at_boundary = frame([("2026-01-01T00:00:00","S1","H",1000,"TRANSFER",0),
                         ("2026-01-02T18:00:00","S2","H",1000,"TRANSFER",0),
                         ("2026-01-03T00:00:00","H","D",1800,"TRANSFER",0)])
    over_boundary = frame([("2026-01-01T00:00:00","S1","H",1000,"TRANSFER",0),
                           ("2026-01-02T18:00:00","S2","H",1000,"TRANSFER",0),
                           ("2026-01-03T00:00:01","H","D",1800,"TRANSFER",0)])
    assert has(at_boundary, "R3")
    assert not has(over_boundary, "R3")

def test_r4_and_r5_shared_48_hour_window_boundary():
    r4 = []
    for i in range(3):
        r4.extend([("2026-01-01T00:00:00","S",f"M{i}",100,"TRANSFER",0),
                   ("2026-01-03T00:00:00",f"M{i}","D",90,"TRANSFER",0)])
    assert has(frame(r4), "R4")
    r4[-1] = ("2026-01-03T00:00:01","M2","D",90,"TRANSFER",0)
    assert not has(frame(r4), "R4")
    r5 = [("2026-01-01T00:00:00",f"S{i}","H",100,"TRANSFER",0) for i in range(3)]
    r5 += [("2026-01-03T00:00:00","H",f"D{i}",80,"TRANSFER",0) for i in range(3)]
    assert has(frame(r5), "R5")
    r5[-1] = ("2026-01-03T00:00:01","H","D2",80,"TRANSFER",0)
    assert not has(frame(r5), "R5")

def test_r6_cycle_seven_day_boundary():
    assert has(frame([("2026-01-01T00:00:00","A","B",100,"TRANSFER",0),
                      ("2026-01-08T00:00:00","B","A",90,"TRANSFER",0)]), "R6")
    assert not has(frame([("2026-01-01T00:00:00","A","B",100,"TRANSFER",0),
                          ("2026-01-08T00:00:01","B","A",90,"TRANSFER",0)]), "R6")

def test_r7_per_hop_24_hour_boundary():
    assert has(frame([("2026-01-01T00:00:00","A","B",100,"TRANSFER",0),
                      ("2026-01-02T00:00:00","B","C",80,"TRANSFER",0),
                      ("2026-01-03T00:00:00","C","D",64,"TRANSFER",0)]), "R7")
    assert not has(frame([("2026-01-01T00:00:00","A","B",100,"TRANSFER",0),
                          ("2026-01-02T00:00:01","B","C",80,"TRANSFER",0),
                          ("2026-01-03T00:00:02","C","D",64,"TRANSFER",0)]), "R7")

def test_r8_rolling_seven_day_boundary():
    assert has(frame([("2026-01-01T00:00:00","A","D1",2400000,"CASH_DEPOSIT",0),
                      ("2026-01-04T00:00:00","A","D2",2400000,"CASH_DEPOSIT",0),
                      ("2026-01-08T00:00:00","A","D3",2400000,"CASH_DEPOSIT",0)]), "R8")
    assert not has(frame([("2026-01-01T00:00:00","A","D1",2400000,"CASH_DEPOSIT",0),
                          ("2026-01-04T00:00:00","A","D2",2400000,"CASH_DEPOSIT",0),
                          ("2026-01-08T00:00:01","A","D3",2400000,"CASH_DEPOSIT",0)]), "R8")

def test_features_are_prior_only_and_ties_do_not_leak():
    d, _ = load_frame(frame([("2026-01-01T00:00:00","A","B",100,"TRANSFER",0),
                             ("2026-01-01T00:00:00","A","C",200,"TRANSFER",1),
                             ("2026-01-01T00:01:00","A","D",300,"TRANSFER",0)]))
    f = temporal_features(d)
    assert f.loc[d.iloc[0].transaction_id, "sender_count_24h"] == 0
    assert f.loc[d.iloc[1].transaction_id, "sender_count_24h"] == 0
    assert f.loc[d.iloc[2].transaction_id, "sender_count_24h"] == 2
    assert not any("label" in col or "account_id" in col for col in f.columns)

def test_lightgbm_temporal_models_tree_shap_and_metrics():
    d, _ = load_frame(synthetic(42, True))
    matches, _ = detect(d)
    features = temporal_features(d)
    trained = train_models(d, features, seed=42)
    assert set(trained["models"]) == {"B2", "B3"}
    assert set(trained["splits"]) == {"train", "validation", "test"}
    assert trained["splits"]["train"] > trained["splits"]["validation"] > 0
    assert trained["splits"]["test"] > 0
    assert all(0 <= trained["models"][name]["scores"].min() <= trained["models"][name]["scores"].max() <= 1 for name in ("B2", "B3"))
    assert trained.get("explainer") is not None
    target = next(case for case in build_cases(d, matches) if case["account"] == "A17")["ids"][0]
    assert reason_codes(trained, features, target)
    evaluation = evaluate_b0_b3(d, features, matches, trained)
    assert len(evaluation["rows"]) == 4
    assert evaluation["status"] == "measured on temporal synthetic test split"
    assert all("pr_auc" in row and "FAC_at_1R" in row for row in evaluation["rows"])

def test_narrative_rejects_injected_facts():
    facts={"26","1,461,000","1,372,000","93.9%"}
    text="A17 has 26 transactions, PKR 1,461,000 received, PKR 1,372,000 forwarded (93.9%). R1 R3 matched."
    assert check_narrative(text,accounts={"A17"},facts=facts,rules={"R1","R3"})[0]
    assert not check_narrative(text+" Date: 2026-02-01; amount 99,000.",accounts={"A17"},facts=facts,rules={"R1","R3"})[0]

def test_a17_persistence_and_export(tmp_path):
    d,_=load_frame(synthetic(42,True)); matches,_=detect(d); cases=build_cases(d,matches)
    cid_case=next(c for c in cases if c["account"]=="A17")
    dbpath=tmp_path/"cases.sqlite"; persist_pipeline(d,matches,cases,"fixture",dbpath)
    con=sqlite3.connect(dbpath)
    assert con.execute("select count(*) from case_transactions where case_id=?",(cid_case["case_id"],)).fetchone()[0]==26
    assert con.execute("select count(*) from rule_matches where rule_code in ('R1','R3')").fetchone()[0]>=2
    incoming=1_461_000; outgoing=1_372_000; ratio=outgoing/incoming
    text=f"Synthetic account A17 has {len(cid_case['ids'])} transactions. PKR {incoming:,.0f} received and PKR {outgoing:,.0f} forwarded ({ratio:.1%}). Rules R1 and R3 matched."
    ok,errors=check_narrative(text,accounts={"A17"},facts={"26",f"{incoming:,.0f}",f"{outgoing:,.0f}",f"{ratio:.1%}"},rules={"R1","R3"})
    assert ok,errors
    folder=write_exports(cid_case["case_id"],cid_case["evidence"],text,tmp_path/"exports")
    from lxml import etree
    xml=etree.parse(str(folder/"demonstration.xml")); root=xml.getroot()
    assert root.get("notice").startswith("Not validated")
    assert root.get("case_id")==cid_case["case_id"]
    assert root.findtext("Narrative")==text
    assert len(root.findall("Transaction"))==26
    csv=pd.read_csv(folder/"transactions.csv")
    assert set(csv.case_id)=={cid_case["case_id"]}
    assert set(csv.transaction_id)==set(cid_case["ids"])
    assert (folder/"report.pdf").read_bytes().startswith(b"%PDF")
