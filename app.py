import streamlit as st
from datetime import datetime

st.set_page_config(
    page_title="ArenaSchedule AI电竞助手",
    page_icon="🎮",
    layout="wide"
)

st.title("🎮 ArenaSchedule AI电竞赛事助手")
st.caption("AI驱动的电竞赛程查询与赛事运营工具")

tab1, tab2, tab3 = st.tabs([
    "🏆 比赛查询",
    "🔥 今日电竞日报",
    "📊 电竞数据中心"
])

with tab1:
    st.subheader("赛事查询")
    keyword = st.text_input("输入战队或赛事，例如 BLG、TES、LPL")

    if st.button("查询比赛"):
        if keyword:
            st.info(f"正在查询：{keyword}")
            st.markdown("""
            ### 🏆 示例比赛卡片

            **BLG VS TES**

            🕒 时间：北京时间 20:00  
            🎮 BO3  
            📍 LPL赛事  
            🔥 状态：未开始

            📺 直播入口：待接入
            """)
        else:
            st.warning("请输入查询内容")

with tab2:
    st.subheader("🔥 今日电竞日报")
    if st.button("生成日报"):
        st.markdown("""
        ## 今日电竞速报

        🏆 LOL：
        - BLG vs TES

        🎯 Valorant：
        - EDG相关赛事

        ⭐ 今日关注：
        重点关注热门战队赛程变化。
        """)

with tab3:
    st.subheader("📊 电竞数据中心")
    st.metric("本周赛事数量", "85")
    st.metric("热门游戏", "League of Legends")
    st.metric("关注战队", "BLG / TES / GEN")
