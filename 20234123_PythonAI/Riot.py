import streamlit as st
import requests
import pandas as pd
import plotly.express as px

# アプリの表示領域を「横いっぱい」に広げる
st.set_page_config(layout="wide")

# 1. APIキーの設定（Secretsから取得）
try:
    RIOT_API_KEY = st.secrets["RIOT_API_KEY"]
except:
    st.error(".streamlit/secrets.toml に RIOT_API_KEY を設定してください。")
    st.stop()
    
# --- 1.5 ユーティリティ・キャッシュ設定 (追加部分) ---

# パッチバージョンの確認
@st.cache_data
def get_latest_version():
    """最新のゲームバージョンを取得"""
    try:
        return requests.get("https://ddragon.leagueoflegends.com/api/versions.json").json()[0]
    except:
        return "14.3.1" # フォールバック

ddragon_ver = get_latest_version()

# 特定の1試合に関する膨大な詳細データを取得し、それを一時保存する
@st.cache_data(ttl=600) # 10分間データを保持
def get_match_detail_cached(match_id, api_key):
    """詳細取得をキャッシュ化してAPI消費を抑える"""
    # 試合のIDを指定して、Riot Gamesの「試合詳細データ保管庫」への住所を作成
    url = f"https://asia.api.riotgames.com/lol/match/v5/matches/{match_id}"
    headers = {"X-Riot-Token": api_key}
    res = requests.get(url, headers=headers)
    return res.json() if res.status_code == 200 else None

@st.cache_data
def get_rune_map(version):
    """ルーンIDと画像パスの対応表を作成"""
    url = f"https://ddragon.leagueoflegends.com/cdn/{version}/data/ja_JP/runesReforged.json"
    runes_data = requests.get(url).json()
    rune_map = {}
    for style in runes_data:
        # パス（Style）のアイコンも保存
        rune_map[style['id']] = style['icon']
        # 各ルーン（Slot）のアイコンを保存
        for slot in style['slots']:
            for rune in slot['runes']:
                rune_map[rune['id']] = rune['icon']
    return rune_map

# バージョン取得の下で呼び出し
rune_map = get_rune_map(ddragon_ver)

# --- 関数定義エリア ---
def get_user_data(name, tag):
    url = f"https://asia.api.riotgames.com/riot/account/v1/accounts/by-riot-id/{name}/{tag}"
    headers = {"X-Riot-Token": RIOT_API_KEY}
    res = requests.get(url, headers=headers)
    return res.json() if res.status_code == 200 else None

def get_match_ids(puuid, count=5): #いったん5で
    # type=ranked を追加することでランク戦のみ取得
    url = f"https://asia.api.riotgames.com/lol/match/v5/matches/by-puuid/{puuid}/ids?start=0&count={count}&type=ranked"
    headers = {"X-Riot-Token": RIOT_API_KEY}
    res = requests.get(url, headers=headers)
    return res.json() if res.status_code == 200 else []

def get_match_detail(match_id):
    url = f"https://asia.api.riotgames.com/lol/match/v5/matches/{match_id}"
    headers = {"X-Riot-Token": RIOT_API_KEY}
    res = requests.get(url, headers=headers)
    return res.json() if res.status_code == 200 else None

def get_league_stats(puuid):
    """PUUIDからサモナーIDを経由してランク情報を取得"""
    headers = {"X-Riot-Token": RIOT_API_KEY}
    
    # 1. まずPUUIDからSummonerIDを取得 (JP1サーバー)
    # 最新の PUUID に対応していないため、一度 SummonerID に変換する必要がある
    acc_url = f"https://jp1.api.riotgames.com/lol/summoner/v4/summoners/by-puuid/{puuid}"
    acc_res = requests.get(acc_url, headers=headers)
    
    # エラーチェック
    if acc_res.status_code != 200:
        # デバッグ用: 何が起きたかコンソール（黒い画面）に表示
        print(f"Summoner API Error: {acc_res.status_code} - {acc_res.text}")
        return None
    
    acc_data = acc_res.json()
    
    # ここで 'id' が存在するか確認
    if 'id' not in acc_data:
        print(f"Key 'id' not found in response: {acc_data}")
        return None
        
    summoner_id = acc_data['id']
    
    # 2. SummonerIDからランク情報を取得
    league_url = f"https://jp1.api.riotgames.com/lol/league/v4/entries/by-summoner/{summoner_id}"
    league_res = requests.get(league_url, headers=headers)
    
    if league_res.status_code != 200:
        print(f"League API Error: {league_res.status_code}")
        return None
        
    return league_res.json()

def get_match_timeline(match_id):
    """特定の試合のタイムライン（出来事の時系列）を取得"""
    url = f"https://asia.api.riotgames.com/lol/match/v5/matches/{match_id}/timeline"
    headers = {"X-Riot-Token": RIOT_API_KEY}
    res = requests.get(url, headers=headers)
    return res.json() if res.status_code == 200 else None

def extract_item_build(timeline_data, puuid):
    try:
        # --- (ID特定ロジックは成功しているので維持) ---
        me_id = None
        p_data = timeline_data['info'].get('participants', [])
        # ... (中略) ...
        # (すでに ParticipantID=9 と特定できているので、ここは既存のコードでOK)
        if isinstance(p_data, list):
            for p in p_data:
                if p.get('puuid') == puuid:
                    me_id = p.get('participantId')
                    break
        elif isinstance(p_data, dict):
            for p_idx, p_info in p_data.items():
                if p_info.get('puuid') == puuid:
                    me_id = p_info.get('participantId') or int(p_idx)
                    break

        if me_id is None: return [], None

        exclude_items = [2003, 2031, 2033, 2055, 2138, 2139, 2140, 3340, 3363, 3364, 2010]
        events = []
        last_item_id = None # 直前のアイテムを記録

        for frame in timeline_data['info'].get('frames', []):
            t_min = frame.get('timestamp', 0) // 60000
            for event in frame.get('events', []):
                if event.get('participantId') == me_id:
                    item_id = event.get('itemId') or event.get('itemid')
                    e_type = event.get('type', '').upper()
                    
                    if item_id and item_id not in exclude_items:
                        # 購入、進化、入手イベントを対象
                        if "PURCHASE" in e_type or "DONE" in e_type:
                            # 【重要】直前のアイテムと同じID、かつ同じ時間(または1分差)なら無視
                            if item_id == last_item_id:
                                continue
                            
                            events.append({"min": t_min, "itemId": item_id})
                            last_item_id = item_id # 記録を更新
        
        return events, me_id
    except Exception as e:
        st.error(f"抽出エラー: {e}")
        return [], None

# --- UI表示エリア ---
st.title("🎮 LoL 個人データ分析ダッシュボード")

# 入力欄
c1, c2 = st.columns(2)
with c1:
    game_name = st.text_input("Game Name", placeholder="森のバフ泥棒")
with c2:
    tag_line = st.text_input("Tag", placeholder="Shaco")

# --- メインロジック ---

# 1. 検索・データ取得ボタン
if st.button("アカウントを探す"):
    user_data = get_user_data(game_name, tag_line)
    if user_data:
        puuid = user_data['puuid']
        st.session_state["saved_puuid"] = puuid
        st.session_state["user_name"] = f"{user_data['gameName']}#{user_data['tagLine']}"
        
        # --- ランク情報の取得 ---
        rank_data = get_league_stats(puuid)
        
        # ここで rank_data が None でないか、かつ空のリストでないかを確認
        if rank_data:
            solo_q = next((item for item in rank_data if item['queueType'] == 'RANKED_SOLO_5x5'), None)
            if solo_q:
                st.session_state["user_rank"] = f"{solo_q['tier']} {solo_q['rank']}"
                st.session_state["user_lp"] = solo_q['leaguePoints']
            else:
                # ランク戦をプレイしていない場合
                st.session_state["user_rank"] = "UNRANKED"
                st.session_state["user_lp"] = 0
        else:
            # データが取得できなかった（Noneが返ってきた）場合の処理
            st.session_state["user_rank"] = "DATA NOT FOUND"
            st.session_state["user_lp"] = 0
            
        st.success(f"{st.session_state['user_name']} を見つけました！")
    else:
        st.error("アカウントが見つかりませんでした。")
        
if st.button("直近50試合のデータを解析"):
    if "saved_puuid" not in st.session_state:
        st.error("先にアカウントを探してください。")
    else:
        # 古いデータをクリア
        if "df_stats" in st.session_state:
            del st.session_state["df_stats"]
            
        with st.spinner("データを取得中..."):
            puuid = st.session_state["saved_puuid"]
            match_ids = get_match_ids(puuid, count=15)
            
            stats_list = []
            progress_bar = st.progress(0)
            
            for i, m_id in enumerate(match_ids):
                detail = get_match_detail_cached(m_id, RIOT_API_KEY)
                
                if detail and 'info' in detail:
                    me = next((p for p in detail['info']['participants'] if p['puuid'] == puuid), None)
                    if not me:
                        continue

                    # --- 全プレイヤー情報の抽出 (インデントに注意！) ---
                    all_players = []
                    for p in detail['info']['participants']:
                        raw_name = p.get('gameName') or p.get('summonerName')
                        if not raw_name or raw_name == "":
                            display_name = p.get('championName', 'Unknown')
                        else:
                            display_name = raw_name

                        all_players.append({
                            "name": display_name,
                            "champion": p['championName'],
                            "teamId": p['teamId'],
                            "puuid": p.get('puuid'),
                            "kills": p['kills'],
                            "deaths": p['deaths'],
                            "assists": p['assists'],
                            "win": p['win']
                        })

                    # 試合時間とCSの計算
                    duration_min = detail['info']['gameDuration'] / 60
                    total_cs = me['totalMinionsKilled'] + me['neutralMinionsKilled']
                    
                    # 1試合の統計をリストに追加
                    stats_list.append({
                        "MatchID": m_id,
                        "Role": me.get('teamPosition') or 'UNKNOWN',
                        "Champion": me['championName'],
                        "Win": "Win" if me['win'] else "Loss",
                        "Kills": me['kills'],
                        "Deaths": me['deaths'],
                        "Assists": me['assists'],
                        "Damage": me['totalDamageDealtToChampions'],
                        "Gold": me['goldEarned'],
                        "Items": [me[f'item{i}'] for i in range(7)],
                        "CS": total_cs,
                        "CS_per_min": round(total_cs / duration_min, 1) if duration_min > 0 else 0,
                        "DurationMin": duration_min,
                        "AllPlayers": all_players,
                        "MyPuuid": puuid,
                        "PrimaryRune": me['perks']['styles'][0]['selections'][0]['perk'], # メインルーンID
                        "SecondaryStyle": me['perks']['styles'][1]['style'], # サブパスID
                        "TotalDamageTaken": me['totalDamageTaken'], # 受けたダメージ
                        "VisionScore": me['visionScore'] # 視界スコア
                    })
                
                progress_bar.progress((i + 1) / len(match_ids))
            
            # 全ループ終了後に保存してリフレッシュ
            if stats_list:
                st.session_state["df_stats"] = pd.DataFrame(stats_list)
                st.rerun()

# --- 2. 表示エリア (統合修正版) ---

if "df_stats" in st.session_state:
    df = st.session_state["df_stats"]
    
    # グラフの直前に追加
    if "user_rank" in st.session_state:
        rank_name = st.session_state["user_rank"]
        lp = st.session_state["user_lp"]
        
        # ランクに応じた色（簡易版）
        rank_color = "#00B8D9" if "PLATINUM" in rank_name else "#50C878" if "EMERALD" in rank_name else "#CE7E00" # GOLDなど
        
        st.markdown(f"""
            <div style="background: #f0f2f6; padding: 15px; border-radius: 10px; text-align: center; border-left: 5px solid {rank_color};">
                <div style="font-size: 0.8em; color: #666;">Current Rank</div>
                <div style="font-size: 1.4em; font-weight: bold; color: {rank_color};">{rank_name}</div>
                <div style="font-size: 1.1em;">{lp} <span style="font-size: 0.7em; color: #999;">LP</span></div>
            </div>
        """, unsafe_allow_html=True)

    # フィルタリング
    selected_role = st.sidebar.selectbox("Role Select", ["ALL"] + sorted(df["Role"].unique().tolist()))
    display_df = df if selected_role == "ALL" else df[df["Role"] == selected_role]

    col_left, col_right = st.columns([1, 2.5])

# --- 左カラム：サマリー & チャンピオン分析 ---
    with col_left:
        st.markdown("### 📈 Summary")
        
        # --- 仮想LP推移グラフ ---
        st.write("**Recent LP Trend (Estimate)**")
        # 試合を古い順に並び替えてLPを計算
        temp_df = display_df.iloc[::-1].copy()
        lp_val = 0
        lp_history = []
        for w in temp_df["Win"]:
            lp_val += 25 if w == "Win" else -25
            lp_history.append(lp_val)
        
        temp_df["LP"] = lp_history
        
        # Plotlyでグラフ作成
        fig = px.line(temp_df, x=range(len(temp_df)), y="LP", 
                    markers=True, template="plotly_white",
                    color_discrete_sequence=["#5383E8"])
        fig.update_layout(height=150, margin=dict(l=0, r=0, t=0, b=0),
                        xaxis_visible=False, yaxis_title="LP Change")
        st.plotly_chart(fig, use_container_width=True, config={'displayModeBar': False})
        
        # 数値の計算
        total_count = len(display_df)
        win_count = (display_df["Win"] == "Win").sum()
        loss_count = total_count - win_count
        win_rate = (win_count / total_count) * 100 if total_count > 0 else 0
        
        avg_k = display_df["Kills"].mean()
        avg_d = display_df["Deaths"].mean()
        avg_a = display_df["Assists"].mean()
        kda = (avg_k + avg_a) / avg_d if avg_d != 0 else (avg_k + avg_a)

        # 1. コンディション診断
        if kda >= 4.0:
            status, color, bg_sub = "🔥 絶好調！", "#E84057", "#FFF1F3"
        elif kda >= 2.5:
            status, color, bg_sub = "✅ 安定しています", "#5383E8", "#ECF2FF"
        else:
            status, color, bg_sub = "⚠️ 立ち回りを見直そう", "#777777", "#F8F9FA"

        st.markdown(f"""
            <div style="background-color: {bg_sub}; padding: 12px 5px; border-radius: 10px; border: 1px solid {color}44; text-align: center; margin-bottom: 15px;">
                <div style="color: {color}; font-size: 1.05em; font-weight: bold; white-space: nowrap;">{status}</div>
                <div style="margin-top: 4px; font-size: 0.8em; color: #555;">Recent KDA: <b style="color:{color};">{kda:.2f}</b></div>
            </div>
        """, unsafe_allow_html=True)

        # 2. 勝率プログレスバー
        st.write(f"**Win Rate: {win_rate:.1f}%**")
        st.markdown(f"""
            <div style="width: 100%; background-color: #E84057; height: 25px; border-radius: 5px; display: flex; overflow: hidden; margin-bottom: 5px;">
                <div style="width: {win_rate}%; background-color: #5383E8; height: 100%; display: flex; align-items: center; justify-content: center; color: white; font-size: 0.8em; font-weight: bold;">
                    {win_count if win_rate > 15 else ""}
                </div>
                <div style="width: {100-win_rate}%; height: 100%; display: flex; align-items: center; justify-content: center; color: white; font-size: 0.8em; font-weight: bold;">
                    {loss_count if (100-win_rate) > 15 else ""}
                </div>
            </div>
        """, unsafe_allow_html=True)

        # 3. KDA詳細
        st.markdown(f"""
            <div style="padding: 15px 0; border-top: 1px solid #eee; border-bottom: 1px solid #eee; margin-bottom: 20px;">
                <div style="font-size: 0.75em; color: #777; font-weight: bold; text-transform: uppercase;">Average KDA</div>
                <div style="font-size: 1.5em; font-weight: bold; color: #333;">{kda:.2f} <span style="font-size: 0.6em; color: #999;">: 1</span></div>
                <div style="font-size: 0.9em; margin-top: 5px;">
                    <span style="color: #333;">{avg_k:.1f}</span> / <span style="color: #E84057;">{avg_d:.1f}</span> / <span style="color: #333;">{avg_a:.1f}</span>
                </div>
            </div>
        """, unsafe_allow_html=True)

        # 4. 得意チャンピオン TOP3
        st.write("**Top Champions**")
        if not display_df.empty:
            champ_stats = display_df.groupby("Champion").agg({
                "Win": lambda x: (x == "Win").sum() / len(x) * 100,
                "Kills": "mean", "Deaths": "mean", "Assists": "mean",
                "Gold": "count"
            }).rename(columns={"Gold": "Count"}).sort_values(["Count", "Win"], ascending=False).head(3)

            for name, row_c in champ_stats.iterrows():
                c_kda = (row_c["Kills"] + row_c["Assists"]) / row_c["Deaths"] if row_c["Deaths"] != 0 else (row_c["Kills"] + row_c["Assists"])
                fixed_name = name.replace(" ", "").replace("'", "")
                if fixed_name == "Wukong": fixed_name = "MonkeyKing"
                c_img = f"https://ddragon.leagueoflegends.com/cdn/{ddragon_ver}/img/champion/{fixed_name}.png"
                
                st.markdown(f"""
                    <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 12px; background: rgba(0,0,0,0.02); padding: 5px; border-radius: 5px;">
                        <img src="{c_img}" style="width: 36px; height: 36px; border-radius: 50%;">
                        <div style="flex-grow: 1;">
                            <div style="font-size: 0.85em; font-weight: bold;">{name} ({int(row_c['Count'])}回)</div>
                            <div style="font-size: 0.75em; color: #555;">
                                <span style="color: {('#5383E8' if row_c['Win'] >= 50 else '#E84057')}; font-weight: bold;">{row_c['Win']:.0f}%</span> 勝率 | 
                                <b>{c_kda:.2f}</b> KDA
                            </div>
                        </div>
                    </div>
                """, unsafe_allow_html=True)

        # --- 5. Counter Analysis (統合セクション) ---
        st.markdown("---")
        st.markdown("### 🏹 Counter Analysis")
        
        # 対策データベース
        CHAMPION_TIPS = {
            "Aatrox": {"items": ["実行人の宣告", "重傷アイテム"], "tips": "Q1, Q2を横に避けるのが基本。回復阻止を早めに買おう。"},
            "Jayce": {"items": ["プレート スチールキャップ"], "tips": "EQコンボの加速弾はミニオンの裏で防げます。近接時のノックバックに注意。"},
            "Yone": {"items": ["ランデュイン オーメン"], "tips": "Q3の竜巻を避けたら反撃のチャンス。Eの戻り際を狙おう。"}
        }

        # DDragonから全チャンピオン名を取得して選択肢を増やす（効率化！）
        all_champs_url = f"https://ddragon.leagueoflegends.com/cdn/{ddragon_ver}/data/ja_JP/champion.json"
        all_champs_data = requests.get(all_champs_url).json()['data']
        champ_list = sorted([c['name'] for c in all_champs_data.values()])

        selected_enemy = st.selectbox("敵チャンピオンを選択して対策を確認", ["未選択"] + champ_list)

        if selected_enemy != "未選択":
            # 英語名に変換（内部処理用）
            internal_name = next((k for k, v in all_champs_data.items() if v['name'] == selected_enemy), selected_enemy)
            
            if internal_name in CHAMPION_TIPS:
                guide = CHAMPION_TIPS[internal_name]
                st.warning(f"**対 {selected_enemy} 対策**")
                st.write(f"💊 **推奨:** {', '.join(guide['items'])}")
                st.info(guide["tips"])
            else:
                st.info(f"💡 {selected_enemy} の個別対策はまだ未登録です。")
            
            # 常にOP.GGへのボタンは表示する
            st.link_button(f"🔍 {selected_enemy} の詳細をOP.GGで見る", f"https://www.op.gg/champions/{internal_name.lower()}/build")
        else:
            st.write("対策を知りたいチャンピオンを選んでください。")
            
# --- 右カラム：マッチ履歴 ---
    with col_right:
        st.markdown("### 🎮 Match History")

        if not display_df.empty:
            # 1. 最初にすべての試合を格納する大きなリストを作る
            output_html_list = []

            for _, row in display_df.iterrows():
                # 基本設定
                is_win = row["Win"] == "Win"
                bg_color = "#ECF2FF" if is_win else "#FFF1F3"
                border_color = "#5383E8" if is_win else "#E84057"
                
                # チャンピオン画像
                c_name = row['Champion'].replace(" ", "").replace("'", "")
                if c_name == "Wukong": c_name = "MonkeyKing"
                c_url = f"https://ddragon.leagueoflegends.com/cdn/{ddragon_ver}/img/champion/{c_name}.png"
                
                # アイテム
                items_html = ""
                for i_id in row.get('Items', [0]*7):
                    if i_id != 0:
                        # title属性を追加してマウスホバーでIDが見えるように
                        items_html += f'<img src="https://ddragon.leagueoflegends.com/cdn/{ddragon_ver}/img/item/{i_id}.png" title="Item: {i_id}" style="width: 22px; height: 22px; border-radius: 4px; margin-right: 2px;">'
                    else:
                        items_html += '<div style="width: 22px; height: 22px; background: rgba(0,0,0,0.1); border-radius: 4px; margin-right: 2px;"></div>'
                # プレイヤーリスト
                p_blue = ""
                p_red = ""
                for p in row.get('AllPlayers', []):
                    p_c_name = p['champion'].replace(" ", "").replace("'", "")
                    if p_c_name == "Wukong": p_c_name = "MonkeyKing"
                    p_c_url = f"https://ddragon.leagueoflegends.com/cdn/{ddragon_ver}/img/champion/{p_c_name}.png"
                    
                    target_name = st.session_state.get("user_name", "").split('#')[0]
                    is_me = p.get('puuid') == st.session_state.get("saved_puuid")
                    p_style = "font-weight: bold; color: #5383E8; border-bottom: 1px solid;" if is_me else "color: #777;"
                    p_name_short = p['name'].split('#')[0]

                    p_unit = f"""
                    <div style="display: flex; align-items: center; gap: 3px; margin-bottom: 1px;">
                        <img src="{p_c_url}" style="width: 14px; height: 14px; border-radius: 2px;">
                        <span style="white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 0.85em; {p_style} max-width: 50px;">{p_name_short}</span>
                    </div>
                    """.replace('\n', '')
                    if p['teamId'] == 100: p_blue += p_unit
                    else: p_red += p_unit

                # 試合カード1枚分の組み立て
                card_html = f"""
                <div style="background-color: {bg_color}; 
                            border-left: 8px solid {border_color}; 
                            padding: 10px 15px; 
                            border-radius: 8px; 
                            margin-bottom: 10px; 
                            display: flex; 
                            flex-direction: row;
                            align-items: center; 
                            justify-content: space-between;
                            width: 100%; 
                            min-width: 600px;
                            box-sizing: border-box; 
                            color: #333;
                            box-shadow: 0 2px 4px rgba(0,0,0,0.05);">
                    
                    <div style="display: flex; align-items: center; gap: 15px; flex-shrink: 0;">
                        <div style="width: 45px; text-align: center;">
                            <b style="color: {border_color}; font-size: 0.85em;">{row['Win']}</b><br>
                            <small style="color: #666; font-size: 0.65em;">{row['Role']}</small>
                        </div>
                        <img src="{c_url}" style="width: 45px; height: 45px; border-radius: 50%; border: 2px solid {border_color};">
                        <div style="width: 85px; text-align: center;">
                            <div style="font-size: 0.9em; font-weight: bold;">
                                {row['Kills']} / <span style="color: #E84057;">{row['Deaths']}</span> / {row['Assists']}
                            </div>
                        </div>
                    </div>

                    <div style="display: flex; justify-content: center; flex: 1; min-width: 160px; padding: 0 10px;">
                        {items_html}
                    </div>

                    <div style="display: flex; align-items: center; flex-shrink: 0; gap: 10px;">
                        <div style="display: flex; gap: 8px; width: 140px; border-left: 1px solid rgba(0,0,0,0.1); padding-left: 10px;">
                            <div style="flex: 1;">{p_blue}</div>
                            <div style="flex: 1;">{p_red}</div>
                        </div>
                        <div style="width: 65px; text-align: right; border-left: 1px solid rgba(0,0,0,0.1); padding-left: 10px;">
                            <div style="font-size: 0.6em; color: #777; font-weight: bold;">DMG</div>
                            <b style="font-size: 0.85em; color: #333;">{row['Damage']:,}</b>
                        </div>
                    </div>
                </div>
                """.replace('\n', '')
                
                output_html_list.append(card_html)

        # 2. 最後に全試合分を合体させて、st.markdown 1回だけで出力！
        # --- マッチ履歴の表示 (詳細展開ver) ---
        if not display_df.empty:
            for i, (_, row) in enumerate(display_df.iterrows()):
                # 先ほど作った card_html を生成
                # (ここでは前回の card_html 生成ロジックが動いていると想定)
                
                # カードを表示しつつ、その下に詳細を展開
                with st.container():
                    st.markdown(output_html_list[i], unsafe_allow_html=True)
                    with st.expander("📊 詳細スタッツ・ルーンを確認"):
                        c1, c2, c3 = st.columns([1, 1, 2])
                        
                        me_detail = next((p for p in row['AllPlayers'] if p.get('puuid') == st.session_state.get("saved_puuid")), None)
                        
                        if me_detail:
                            with c1:
                                st.write("**Runes**")
                                rune_id = row['PrimaryRune']
                                sub_style_id = row['SecondaryStyle']
                                
                                # DDragonのURL形式に合わせる
                                base_url = "https://ddragon.leagueoflegends.com/cdn/img/"
                                
                                # メインルーンとサブパスの画像を取得
                                main_rune_img = base_url + rune_map.get(rune_id, "")
                                sub_style_img = base_url + rune_map.get(sub_style_id, "")
                                
                                # HTMLで横に並べて表示
                                st.markdown(f"""
                                    <div style="display: flex; gap: 10px; align-items: center; background: rgba(0,0,0,0.05); padding: 10px; border-radius: 8px;">
                                        <div style="text-align: center;">
                                            <img src="{main_rune_img}" style="width: 40px; height: 40px; filter: drop-shadow(0 0 2px rgba(0,0,0,0.5));">
                                            <div style="font-size: 0.6em; color: #666; margin-top: 2px;">Main</div>
                                        </div>
                                        <div style="text-align: center;">
                                            <img src="{sub_style_img}" style="width: 25px; height: 25px; opacity: 0.8;">
                                            <div style="font-size: 0.6em; color: #666; margin-top: 2px;">Sub</div>
                                        </div>
                                    </div>
                                """, unsafe_allow_html=True)
                                
                                st.metric("Vision Score", row['VisionScore'])

                            with c2:
                                st.write("**Battle Stats**")
                                st.write(f"⚔️ DMG dealt: {row['Damage']:,}")
                                st.write(f"🛡️ DMG taken: {row['TotalDamageTaken']:,}")
                                
                            # --- 右カラム：マッチ履歴エリア (修正版) ---
                            with c3:
                                st.write("**📦 Item Build**")
                                
                                # 修正ポイント: ボタンではなく popover を使用
                                # --- c3内の popover の中身を以下に差し替え ---
                            with st.popover("購入順を確認"):
                                m_id = row.get('MatchID')
                                if m_id:
                                    with st.spinner("タイムライン取得中..."):
                                        build, identified_id = extract_item_build(get_match_timeline(m_id), st.session_state["saved_puuid"])
                                        
                                        if build:
                                            cols_per_page = 8 # 1行に出す数を少し増やす
                                            for i in range(0, len(build), cols_per_page):
                                                batch = build[i:i + cols_per_page]
                                                # 矢印のカラム比率を 0.2 にして、さらに狭くする
                                                col_ratios = []
                                                for j in range(len(batch)):
                                                    col_ratios.append(1) # アイテム用
                                                    if j < len(batch) - 1:
                                                        col_ratios.append(0.2) # 矢印用
                                                
                                                cols = st.columns(col_ratios)
                                                
                                                for idx, item in enumerate(batch):
                                                    col_idx = idx * 2
                                                    with cols[col_idx]:
                                                        i_img = f"https://ddragon.leagueoflegends.com/cdn/{ddragon_ver}/img/item/{item['itemId']}.png"
                                                        st.image(i_img, width=40)
                                                        st.caption(f"{item['min']}m")
                                                    
                                                    if idx < len(batch) - 1:
                                                        with cols[col_idx + 1]:
                                                            # 矢印の位置を少し下に調整
                                                            st.markdown("<div style='padding-top:22px; color:#ccc; font-size:12px;'>→</div>", unsafe_allow_html=True)
                        
                                            st.info("※ タイムラインから抽出した購入順です。")
                                        else:
                                            st.warning("この試合の購入履歴が見つかりませんでした。")
                                            # 万が一のデバッグ用
                                            st.write(f"DEBUG: ParticipantID = {identified_id}")
                                            st.caption("※ 試合開始直後や、カスタム戦の一部ではデータが生成されないことがあります。")