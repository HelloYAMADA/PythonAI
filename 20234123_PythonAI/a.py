from openai import OpenAI
import streamlit as st

client = OpenAI(
    base_url="http://localhost:1234/v1",
    api_key="lm-studio"
)

quest = st.text_input("Aiへの質問を入力")
stream = client.chat.completions.create(
    model = "google/gemma-3-4b",
    messages = [
        {"role":"system","content":"あなたの約に立つAIアシスタントです。"},
        {"role":"user","content":"今日の天気を教えて。"}
    ],
    temperature=0.7,
)

st.write(stream.choices[0].message.content)