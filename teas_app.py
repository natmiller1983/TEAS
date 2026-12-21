
import json, os, sqlite3, time, random
import pandas as pd
import streamlit as st
from openai import OpenAI  # works with any OpenAI-compatible endpoint

MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
client = OpenAI()  # set OPENAI_API_KEY (and OPENAI_BASE_URL for other providers)

# Section -> subtopics (from ATI's TEAS 7 content outline) and pace in minutes/question
SECTIONS = {
    "Reading": (["Key ideas and details", "Craft and structure", "Integration of knowledge and ideas"], 1.2),
    "Math": (["Numbers and algebra", "Measurement and data"], 1.5),
    "Science": (["Human anatomy and physiology", "Biology", "Chemistry", "Scientific reasoning"], 1.2),
    "English": (["Conventions of standard English", "Knowledge of language", "Vocabulary"], 1.0),
}

db = sqlite3.connect("teas.db", check_same_thread=False)
db.execute("""CREATE TABLE IF NOT EXISTS attempts(
  ts REAL, section TEXT, subtopic TEXT, correct INT, seconds REAL, allowed REAL)""")
db.execute("""CREATE TABLE IF NOT EXISTS bank(
  id INTEGER PRIMARY KEY, section TEXT, subtopic TEXT, q TEXT, choices TEXT, answer INT, why TEXT)""")

PROMPT = """Write {n} original TEAS-style multiple-choice practice questions.
Section: {section}. Subtopic: {sub}. Level: adult nursing-school applicant.
Return JSON: {{"questions":[{{"q":str,"choices":[4 strings],"answer":0-3 index,"why":str}}]}}.
Each question must have exactly one correct answer. Do not copy published test-prep questions."""

def generate(section, sub, n=5):
    r = client.chat.completions.create(
        model=MODEL, response_format={"type": "json_object"},
        messages=[{"role": "user", "content": PROMPT.format(n=n, section=section, sub=sub)}])
    for x in json.loads(r.choices[0].message.content)["questions"]:
        if len(x["choices"]) == 4 and x["answer"] in range(4):
            db.execute("INSERT INTO bank(section,subtopic,q,choices,answer,why) VALUES(?,?,?,?,?,?)",
                       (section, sub, x["q"], json.dumps(x["choices"]), x["answer"], x["why"]))
    db.commit()

def draw(section, n):
    rows = db.execute("SELECT * FROM bank WHERE section=? ORDER BY RANDOM() LIMIT ?", (section, n)).fetchall()
    return rows

st.title("TEAS Timed Drills")
tab_drill, tab_dash, tab_bank = st.tabs(["Drill", "Dashboard", "Question bank"])

with tab_bank:
    sec = st.selectbox("Section", list(SECTIONS), key="bsec")
    if st.button("Generate 5 questions per subtopic"):
        for sub in SECTIONS[sec][0]:
            generate(sec, sub)
        st.success("Done. Spot-check the answers before drilling!")
    st.dataframe(pd.read_sql("SELECT section, subtopic, COUNT(*) n FROM bank GROUP BY 1,2", db))

with tab_drill:
    sec = st.selectbox("Section", list(SECTIONS), key="dsec")
    n = st.slider("Questions", 5, 20, 10)
    if st.button("Start drill"):
        qs = draw(sec, n)
        if not qs:
            st.warning("Generate questions first (Question bank tab).")
        else:
            st.session_state.drill = dict(section=sec, qs=qs, i=0, t0=time.time(), done=[])
    d = st.session_state.get("drill")
    if d and d["i"] < len(d["qs"]):
        _, section, sub, q, ch, ans, why = d["qs"][d["i"]]
        allowed = SECTIONS[section][1] * 60
        elapsed = time.time() - d["t0"]
        st.progress(min(elapsed / allowed, 1.0), text=f"Q{d['i']+1}/{len(d['qs'])}  |  {int(elapsed)}s of {int(allowed)}s")
        pick = st.radio(q, json.loads(ch), index=None, key=f"q{d['i']}")
        if st.button("Submit") and pick is not None:
            choices = json.loads(ch)
            ok = choices.index(pick) == ans
            db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,?)",
                       (time.time(), section, sub, int(ok), time.time() - d["t0"], allowed))
            db.commit()
            d["done"].append((ok, why, choices[ans]))
            d["i"] += 1
            d["t0"] = time.time()
            st.rerun()
    elif d:
        right = sum(o for o, _, _ in d["done"])
        st.success(f"Finished: {right}/{len(d['done'])} correct")
        for k, (o, why, a) in enumerate(d["done"], 1):
            st.write(f"{k}. {'Correct' if o else 'Missed'} - answer: {a}. {why}")

with tab_dash:
    df = pd.read_sql("SELECT * FROM attempts", db)
    if df.empty:
        st.info("No attempts yet.")
    else:
        df["on_pace"] = df.seconds <= df.allowed
        st.metric("Overall accuracy", f"{df.correct.mean():.0%}")
        st.subheader("Accuracy by section")
        st.bar_chart(df.groupby("section").correct.mean())
        st.subheader("Weakest subtopics")
        st.dataframe(df.groupby(["section", "subtopic"]).agg(
            attempts=("correct", "size"), accuracy=("correct", "mean"),
            avg_seconds=("seconds", "mean"), on_pace=("on_pace", "mean")
        ).sort_values("accuracy"))
        st.subheader("Accuracy over time")
        df["day"] = pd.to_datetime(df.ts, unit="s").dt.date
        st.line_chart(df.groupby("day").correct.mean())
