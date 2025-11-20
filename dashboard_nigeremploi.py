# filename: dashboard_nigeremploi.py
# ---------------------------------------------------------
# Tableau de bord interactif pour "nigeremploi_offres.csv"
# Dépendances : streamlit, pandas, plotly
# Lancer : streamlit run dashboard_nigeremploi.py
# ---------------------------------------------------------

import io
import pandas as pd
import plotly.express as px
import streamlit as st
from datetime import datetime

st.set_page_config(
    page_title="Analyse NigerEmploi",
    page_icon="📊",
    layout="wide",
)

# ---------- Chargement des données ----------
@st.cache_data(show_spinner=False)
def load_csv(path: str) -> pd.DataFrame:
    return pd.read_csv(path)

@st.cache_data(show_spinner=False)
def load_csv_bytes(b: bytes) -> pd.DataFrame:
    return pd.read_csv(io.BytesIO(b))

st.title("📊 Tableau de bord — Offres d’emploi (NigerEmploi)")
st.caption("Astuce : utilise les filtres à gauche pour affiner l’analyse. Tu peux aussi importer un autre CSV identique au format de colonnes.")

with st.sidebar:
    st.header("📂 Source de données")
    uploaded = st.file_uploader("Importer un CSV (optionnel)", type=["csv"])
    default_path = "data/nigeremploi_offres.csv"
    use_default = st.toggle(f"Utiliser le fichier local par défaut\n{default_path}", value=True, help="Décoche si tu veux forcer l’upload.")

df = pd.DataFrame()
load_error = None
try:
    if uploaded is not None and not use_default:
        df = load_csv_bytes(uploaded.getvalue())
    else:
        df = load_csv(default_path)
except Exception as e:
    load_error = str(e)

if load_error:
    st.error(f"Impossible de charger les données : {load_error}")
    st.stop()

if df.empty:
    st.warning("Le fichier chargé est vide.")
    st.stop()

# ---------- Prétraitement minimal ----------
expected_cols = [
    "url","numero","titre","employeur","secteur","type_contrat","lieu","diplome",
    "categorie","experience","langue","date_publication","date_mise_a_jour",
    "date_limite","emails","texte_integral"
]
missing = [c for c in expected_cols if c not in df.columns]
if missing:
    st.warning(f"Colonnes manquantes détectées : {missing}. Le dashboard s’adapte mais certaines vues peuvent être limitées.")

for col in ["lieu","employeur","type_contrat","categorie","secteur","langue","titre"]:
    if col in df.columns:
        df[col] = df[col].astype(str).replace({"nan":"Non spécifié"}).fillna("Non spécifié").str.strip()

# Dates (si présentes)
for dcol in ["date_publication","date_mise_a_jour","date_limite"]:
    if dcol in df.columns:
        df[dcol] = pd.to_datetime(df[dcol], dayfirst=True, errors="coerce")

# Périodes
if "date_publication" in df.columns:
    df["mois_pub"] = df["date_publication"].dt.to_period("M").astype(str)
    df["annee_pub"] = df["date_publication"].dt.year
else:
    df["mois_pub"] = "Inconnue"
    df["annee_pub"] = "Inconnue"

# ---------- Filtres ----------
with st.sidebar:
    st.header("🧰 Filtres")
    # Période de publication
    if "date_publication" in df.columns and df["date_publication"].notna().any():
        min_d, max_d = df["date_publication"].min(), df["date_publication"].max()
        d_start, d_end = st.date_input(
            "Fenêtre de publication",
            value=(min_d.date(), max_d.date()),
            min_value=min_d.date(), max_value=max_d.date()
        )
    else:
        d_start = d_end = None

    # Listes déroulantes
    pick_lieu = st.multiselect("Ville / Localisation", sorted(df["lieu"].dropna().unique()) if "lieu" in df else [])
    pick_secteur = st.multiselect("Secteur", sorted(df["secteur"].dropna().unique()) if "secteur" in df else [])
    pick_contrat = st.multiselect("Type de contrat", sorted(df["type_contrat"].dropna().unique()) if "type_contrat" in df else [])
    pick_employeur = st.multiselect("Employeur", sorted(df["employeur"].dropna().unique()) if "employeur" in df else [])

    st.markdown("---")
    search_text = st.text_input("🔎 Recherche texte (titre / description)", "")

# Application des filtres
fdf = df.copy()

# Fenêtre temporelle
if d_start and d_end and "date_publication" in fdf.columns and fdf["date_publication"].notna().any():
    mask_date = (fdf["date_publication"] >= pd.to_datetime(d_start)) & (fdf["date_publication"] <= pd.to_datetime(d_end))
    fdf = fdf[mask_date]

# Multi-filtres
def apply_in(col, picks):
    if col in fdf.columns and picks:
        return fdf[col].isin(picks)
    return pd.Series([True]*len(fdf), index=fdf.index)

mask = (
    apply_in("lieu", pick_lieu) &
    apply_in("secteur", pick_secteur) &
    apply_in("type_contrat", pick_contrat) &
    apply_in("employeur", pick_employeur)
)
fdf = fdf[mask]

# Recherche texte simple
if search_text:
    st.sidebar.caption("La recherche scanne `titre` et `texte_integral` si disponibles.")
    mask_txt = pd.Series([True]*len(fdf), index=fdf.index)
    if "titre" in fdf.columns:
        mask_txt &= fdf["titre"].str.contains(search_text, case=False, na=False)
    if "texte_integral" in fdf.columns:
        mask_txt |= fdf["texte_integral"].astype(str).str.contains(search_text, case=False, na=False)
    fdf = fdf[mask_txt]

# ---------- KPIs ----------
c1, c2, c3, c4 = st.columns(4)
c1.metric("Nombre d'offres", len(fdf))
if "employeur" in fdf:
    c2.metric("Employeurs uniques", fdf["employeur"].nunique())
if "lieu" in fdf:
    c3.metric("Lieux uniques", fdf["lieu"].nunique())
if "type_contrat" in fdf:
    top_contrat = fdf["type_contrat"].value_counts().idxmax() if not fdf.empty else "—"
    c4.metric("Contrat dominant", top_contrat)

st.markdown("---")

# ---------- Graphiques ----------
if fdf.empty:
    st.warning("Aucune donnée ne correspond aux filtres sélectionnés.")
else:
    # Top villes
    if "lieu" in fdf:
        vc_ville = (
            fdf["lieu"].fillna("Non spécifié")
            .value_counts()
            .head(10)
            .reset_index(name="count")
            .rename(columns={"index": "lieu"})
        )
        fig1 = px.bar(vc_ville, x="lieu", y="count", title="Top 10 des villes",
                      labels={"lieu": "Ville", "count": "Nombre d'offres"})
        fig1.update_layout(xaxis={'categoryorder': 'total descending'})
    else:
        fig1 = None

    # Top employeurs
    if "employeur" in fdf:
        vc_emp = (
            fdf["employeur"].fillna("Non spécifié")
            .value_counts()
            .head(10)
            .reset_index(name="count")
            .rename(columns={"index": "employeur"})
        )
        fig2 = px.bar(vc_emp, x="employeur", y="count", title="Top 10 des employeurs",
                      labels={"employeur": "Employeur", "count": "Nombre d'offres"})
        fig2.update_layout(xaxis={'categoryorder': 'total descending'})
    else:
        fig2 = None

    # Série temporelle (par mois)
    if "date_publication" in fdf and fdf["date_publication"].notna().any():
        ts = (
            fdf.assign(mois=lambda x: x["date_publication"].dt.to_period("M").astype(str))
              .groupby("mois").size().reset_index(name="count")
              .sort_values("mois")
        )
        fig3 = px.line(ts, x="mois", y="count", markers=True,
                       title="Évolution des offres par mois",
                       labels={"mois": "Mois", "count": "Nombre d'offres"})
    else:
        fig3 = None

    colA, colB = st.columns(2)
    with colA:
        if fig1 is not None:
            st.plotly_chart(fig1, use_container_width=True)
    with colB:
        if fig2 is not None:
            st.plotly_chart(fig2, use_container_width=True)

    if fig3 is not None:
        st.plotly_chart(fig3, use_container_width=True)

# ---------- Tableau & export ----------
st.subheader("📋 Offres filtrées")
show_cols = [c for c in ["titre","employeur","lieu","type_contrat","secteur","date_limite","date_publication","url"] if c in fdf.columns]
if not show_cols:
    show_cols = fdf.columns.tolist()
st.dataframe(fdf[show_cols], use_container_width=True, hide_index=True)

# Export CSV filtré
csv_bytes = fdf.to_csv(index=False).encode("utf-8")
st.download_button(
    label="💾 Télécharger les données filtrées (CSV)",
    data=csv_bytes,
    file_name=f"nigeremploi_offres_filtres_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
    mime="text/csv",
)

st.markdown("---")
st.caption("Dashboard Streamlit • Plotly • Pandas — prêt pour la data story sur NigerEmploi ✅")
