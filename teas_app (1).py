
import json, os, sqlite3, time, random
import pandas as pd
import streamlit as st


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

def add_questions(section, sub, raw):
    data = json.loads(raw)
    items = data["questions"] if isinstance(data, dict) else data
    n = 0
    for x in items:
        if len(x["choices"]) == 4 and x["answer"] in range(4):
            db.execute("INSERT INTO bank(section,subtopic,q,choices,answer,why) VALUES(?,?,?,?,?,?)",
                       (section, sub, x["q"], json.dumps(x["choices"]), x["answer"], x["why"]))
            n += 1
    db.commit()
    return n

PROMPT = """Write 10 original TEAS-style multiple-choice practice questions.
Section: {section}. Subtopic: {sub}. Level: adult nursing-school applicant.
Reply with ONLY JSON like: {{"questions":[{{"q":"...","choices":["A","B","C","D"],"answer":0,"why":"..."}}]}}
"answer" is the index (0-3) of the correct choice. Exactly one correct answer each."""

def draw(section, n):
    rows = db.execute("SELECT * FROM bank WHERE section=? ORDER BY RANDOM() LIMIT ?", (section, n)).fetchall()
    return rows

st.title("TEAS Timed Drills")
tab_drill, tab_dash, tab_bank = st.tabs(["Drill", "Dashboard", "Question bank"])

with tab_bank:
    sec = st.selectbox("Section", list(SECTIONS), key="bsec")
    sub = st.selectbox("Subtopic", SECTIONS[sec][0])
    st.write("1. Copy this prompt into ChatGPT (or any AI chat):")
    st.code(PROMPT.format(section=sec, sub=sub), language="text")
    raw = st.text_area("2. Paste the AI's JSON reply here")
    if st.button("Add questions") and raw.strip():
        try:
            raw = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
            st.success(f"Added {add_questions(sec, sub, raw)} questions. Spot-check the answers!")
        except Exception as e:
            st.error(f"Could not read that reply: {e}")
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
