"""T12 : interface Streamlit (livrable 3, section 3.3 : E1, E2, E3 et page « Modèles »).
T20 : finition pour la soutenance (thème, tableau à sélection, onglets, cartes), même logique.

Branchée uniquement sur l'API de T11 (API_URL, défaut http://127.0.0.1:8000) : aucune
connexion à la base. La page « Modèles » lit les fichiers versionnés results/m*_metrics.json
et results/m1_confusion.csv ; E3 propose des exemples lus dans data/workload/queries.jsonl et
tests/eval/cases.yaml.

Lancement (API déjà lancée par « uvicorn src.api.main:app ») :
    streamlit run src/ui/app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:  # streamlit run ajoute src/ui au chemin, pas la racine
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from src.agent.explain import fr, ligne_recommandation, pct  # noqa: E402
from src.ui.client import TIMEOUT_RECOMMEND_S, ApiClient, ApiError  # noqa: E402
from src.ui.format import (  # noqa: E402
    BLEU,
    ETAPES_AGENT,
    MARINE,
    SAISIE_LIBRE,
    STATUT_PROPOSE,
    bandeau_e2,
    cause_fr,
    decisive,
    duree,
    etiquette,
    exemples_e3,
    matrice_confusion,
    md,
    metriques_modeles,
    motif_non_fiable,
    nom_requete,
    objectifs_l1,
    plan_markdown,
    style_candidats,
    style_matrice,
    tableau_candidats,
    tableau_e1,
    temps_mesure_ms,
)

PAGES = ("Requêtes lentes", "Estimation", "Modèles")
BASES = ("tpch", "tpch_sf01")
SANS_EXECUTION = "cause estimée sans exécution"
NON_FIABLE = "Estimation non fiable"
ALERTE_NON_EVALUABLE = "Alerte de lenteur non évaluable : estimation non fiable."
AVERTISSEMENT_INDEX = (
    "À appliquer par un humain, de préférence avec `CREATE INDEX CONCURRENTLY`. Le gain affiché "
    "est un gain de coût estimé par l'optimiseur, pas un gain de temps garanti."
)
BADGE_LECTURE_SEULE = "Lecture seule (readonly_user)"
API_OK = "API joignable"
API_KO = "API injoignable"

# Corps à 18 px pour le vidéoprojecteur : Streamlit exprime ses tailles en rem, on fixe donc
# la racine. Les badges de l'en-tête portent leur sens par le texte, la couleur ne fait que
# le doubler.
CSS = f"""
<style>
html {{ font-size: 18px !important; }}
.block-container {{ padding-top: 1.5rem; max-width: 100%; }}
h1, h2, h3 {{ color: {MARINE}; }}
.t20-entete {{ display: flex; align-items: center; gap: .75rem; flex-wrap: wrap;
  background: {MARINE}; color: #FFFFFF; padding: .6rem 1rem; border-radius: .5rem;
  margin-bottom: 1rem; }}
.t20-entete .titre {{ font-weight: 700; font-size: 1.15rem; margin-right: auto; }}
.t20-badge {{ display: inline-block; padding: .15rem .6rem; border-radius: 1rem;
  font-weight: 600; font-size: .9rem; border: 1px solid #FFFFFF; }}
.t20-ro {{ background: {BLEU}; color: #FFFFFF; }}
.t20-ok {{ background: #DCEFD9; color: #1E4620; }}
.t20-ko {{ background: #F8D7DA; color: #721C24; }}
[data-testid="stMetricValue"] {{ font-size: 1.8rem; }}
[data-testid="stMetricLabel"] p {{ font-size: .95rem; }}
.stTabs [data-baseweb="tab"] p {{ font-size: 1.05rem; font-weight: 600; }}
</style>
"""


def client() -> ApiClient:
    """Client de l'API ; les tests en placent un simulé dans st.session_state['client']."""
    if "client" not in st.session_state:
        st.session_state["client"] = ApiClient()
    return st.session_state["client"]


def appel(fn, *args, **kwargs):
    """Appelle l'API ; en cas d'erreur, l'affiche et renvoie None."""
    try:
        return fn(*args, **kwargs)
    except ApiError as exc:
        st.error(exc.message)
        return None


def ouvrir_e2(queryid: int) -> None:
    st.session_state["e2"] = queryid


def fermer_e2() -> None:
    st.session_state.pop("e2", None)


def entete(db: str) -> None:
    ok = client().health()
    etat = (f'<span class="t20-badge t20-ok">● {API_OK}</span>' if ok
            else f'<span class="t20-badge t20-ko">✕ {API_KO}</span>')  # fmt: skip
    st.markdown(
        '<div class="t20-entete"><span class="titre">Agent d\'optimisation PostgreSQL</span>'
        f'<span class="t20-badge t20-ro">🔒 {BADGE_LECTURE_SEULE}</span>'
        f'<span class="t20-badge t20-ro">Base : {db}</span>{etat}</div>',
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------- E1


def ecran_e1(db: str) -> None:
    haut = st.columns([5, 1])
    haut[0].title("Requêtes lentes")
    cles = st.session_state.setdefault("e1", {})
    rafraichir = haut[1].button(
        "Rafraîchir", help="Relit pg_stat_statements et recalcule les causes"
    )
    if rafraichir or db not in cles:
        with st.spinner("Lecture de pg_stat_statements et cause estimée par M1-est…"):
            res = appel(client().slow_queries, db, 10, refresh=rafraichir)
        if res is None:
            return
        cles[db] = res
    res = cles[db]
    st.info(
        f"Connecté à `{res['base']}` – lecture seule (`readonly_user`) · "
        f"dernier rafraîchissement : {res['rafraichi_le']}"
        + (" (cache de l'API)" if res.get("en_cache") else "")
    )
    reqs = sorted(res["requetes"], key=lambda r: r.get("part_temps_total") or 0, reverse=True)
    if not reqs:
        st.warning("pg_stat_statements est vide pour cette base : lancer la charge (T3).")
        return
    st.caption(
        "Cause : M1-est sur le plan obtenu par EXPLAIN seul (« " + SANS_EXECUTION + " »). "
        "Tri par part du temps total décroissante ; cliquer une ligne pour la sélectionner, "
        "puis « Analyser »."
    )
    event = st.dataframe(
        tableau_e1(reqs),
        hide_index=True,
        use_container_width=True,
        on_select="rerun",
        selection_mode="single-row",
        key=f"e1_table_{db}",
        column_config={
            "Rang": st.column_config.NumberColumn("#", width="small"),
            "Requête": st.column_config.TextColumn("Requête", width="large"),
            "Part du temps": st.column_config.ProgressColumn(
                "Part du temps total", min_value=0, max_value=100, format="%.1f %%"
            ),
            "Cause estimée (M1-est)": st.column_config.TextColumn(width="medium"),
            "Appels": st.column_config.NumberColumn(format="%d"),
            "Moyen (ms)": st.column_config.NumberColumn(format="%.1f"),
            "Total (s)": st.column_config.NumberColumn(format="%.1f"),
        },
    )
    ids = [r["queryid"] for r in reqs]
    noms = {r["queryid"]: nom_requete(r) for r in reqs}
    # La ligne cliquée alimente la liste « Requête sélectionnée » (seulement quand la
    # sélection du tableau change, pour ne pas écraser un choix fait dans la liste).
    lignes = list(getattr(getattr(event, "selection", None), "rows", []) or [])
    if lignes != st.session_state.get("_e1_sel_prec"):
        st.session_state["_e1_sel_prec"] = lignes
        if lignes and lignes[0] < len(ids):
            st.session_state["e1_choix"] = ids[lignes[0]]
    if st.session_state.get("e1_choix") not in ids:
        st.session_state.pop("e1_choix", None)
    choix_col, bouton_col = st.columns([5, 1], vertical_alignment="bottom")
    choix = choix_col.selectbox("Requête sélectionnée", ids, format_func=noms.get, key="e1_choix")
    bouton_col.button("Analyser", type="primary", on_click=ouvrir_e2, args=(choix,),
                      use_container_width=True)  # fmt: skip


# ---------------------------------------------------------------- E2


def appeler_agent(db: str, queryid: int) -> dict | None:
    """/recommend sous st.status : les 5 étapes du graphe sont listées pour expliquer
    l'attente ; l'interface ne suit pas leur avancement réel (l'API répond en une fois)."""
    erreur = None
    with st.status(
        f"L'agent analyse la requête : jusqu'à 2 min (délai de l'interface : "
        f"{TIMEOUT_RECOMMEND_S:.0f} s)…",
        expanded=True,
    ) as statut:
        st.caption(
            "Étapes du graphe de l'agent, listées à titre indicatif : l'interface ne suit pas "
            "leur avancement, elle attend la réponse complète de l'API."
        )
        st.markdown("\n".join(f"{i}. {e}" for i, e in enumerate(ETAPES_AGENT, 1)))
        try:
            res = client().recommend(queryid, db)
        except ApiError as exc:
            res, erreur = None, exc
        statut.update(
            label="Analyse terminée" if erreur is None else "Analyse interrompue (erreur)",
            state="complete" if erreur is None else "error",
            expanded=False,
        )
    if erreur is not None:
        st.error(erreur.message)
    return res


def ecran_e2(db: str, queryid: int) -> None:
    st.button("← Retour aux requêtes lentes", on_click=fermer_e2)
    st.title("Diagnostic et recommandation")
    cache = st.session_state.setdefault("e2_cache", {})
    if (db, queryid) not in cache:
        res = appeler_agent(db, queryid)
        if res is None:
            return
        cache[(db, queryid)] = res
    res = cache[(db, queryid)]
    diag, plan = res["diagnostic"], res["plan"]
    st.caption(f"queryid {queryid} · {res.get('source', '')} · base `{db}`")

    for col, (libelle, valeur) in zip(st.columns(3), bandeau_e2(res), strict=True):
        with col.container(border=True):
            st.metric(libelle, valeur)

    reco_tab, diag_tab, plan_tab = st.tabs(["Recommandation", "Diagnostic", "Plan"])

    with reco_tab:
        reco = res.get("recommandation")
        if not diag.get("recherche_index"):
            st.info(ligne_recommandation(diag, None))
        else:
            lignes = tableau_candidats(reco)
            if lignes:
                seuil = (reco or {}).get("seuil_gain_pct", 20)
                st.caption(
                    f"Index vérifiés par HypoPG ; proposés si le gain vérifié dépasse "
                    f"{fr(seuil)} %. Ligne verte : proposé ; lignes grises : rejetés "
                    "(statut écrit dans la colonne « Statut »)."
                )
                df = pd.DataFrame(lignes)
                df = df[["Statut"] + [c for c in df.columns if c != "Statut"]]
                st.dataframe(style_candidats(df), hide_index=True, use_container_width=True)
            if not any(x["Statut"] == STATUT_PROPOSE for x in lignes):
                st.info(ligne_recommandation(diag, reco))
        script = res.get("script") or []
        if script:
            st.markdown("**Copier le script** (bouton de copie en haut à droite du bloc)")
            st.code("\n".join(script), language="sql")
            st.warning(AVERTISSEMENT_INDEX)

    with diag_tab:
        gauche, droite = st.columns([1, 1])
        with gauche, st.container(border=True):
            titre = "Cause prédite" if plan.get("execute") else "Cause estimée sans exécution"
            st.markdown(f"### {titre} : {etiquette(diag['cause'], diag['confiance'])}")
            st.caption(f"{diag['modele']} · {diag['libelle_modele']}")
            if not plan.get("execute"):
                st.warning(f"**{SANS_EXECUTION.capitalize()}** ({diag['modele']}) : "
                           "les valeurs mesurées (act_*) ne sont pas disponibles.")  # fmt: skip
            if diag.get("hors_domaine"):
                st.warning(f"Hors domaine : {diag['hors_domaine']}")
            st.markdown("**Ce qui a le plus pesé**")
            for d in diag.get("decisives", []):
                st.markdown(f"- {md(decisive(d))}")
            regles = diag.get("regles") or {}
            if regles:
                st.caption(
                    f"Second avis (règles) : {cause_fr(regles.get('cause'))}, "
                    f"{regles.get('justification', '')}"
                )
        with droite:
            st.markdown("**Explication**")
            st.markdown("\n".join(f"- {md(ligne)}" for ligne in res.get("explication", [])))

    with plan_tab:
        mesure = temps_mesure_ms(plan.get("json", []))
        if plan.get("execute"):
            st.markdown(f"Mode `{plan['mode']}` · temps d'exécution mesuré : **{duree(mesure)}**")
        else:
            st.warning(
                f"Plan estimé, requête non exécutée (`{plan['mode']}`)"
                + (f" : {plan['repli']}" if plan.get("repli") else "")
            )
        if plan.get("json"):
            st.markdown(plan_markdown(plan["json"]))
        with st.expander("Requête analysée (SQL)"):
            st.code(res["sql"], language="sql")


# ---------------------------------------------------------------- E3


@st.cache_data
def _exemples() -> list[dict]:
    return exemples_e3()


def charger_exemple() -> None:
    choix = st.session_state.get("e3_exemple")
    ex = next((e for e in _exemples() if e["label"] == choix), None)
    if ex is not None:
        st.session_state["e3_sql"] = ex["sql"]
        st.session_state["e3_db"] = ex["db"]


def ecran_e3(db: str) -> None:
    st.title("Estimation avant exécution")
    st.caption(
        "Requête non exécutée : plan obtenu par `EXPLAIN` sans `ANALYZE`. "
        "Estimation valable pour la machine d'entraînement."
    )
    exemples = _exemples()
    st.selectbox(
        "Exemple (charge TPC-H ou jeu de test), ou saisie libre",
        [SAISIE_LIBRE] + [e["label"] for e in exemples],
        key="e3_exemple",
        on_change=charger_exemple,
    )
    sql = st.text_area("Requête SELECT", height=220, key="e3_sql",
                       placeholder="SELECT … (une seule instruction SELECT)")  # fmt: skip
    if "e3_db" not in st.session_state:
        st.session_state["e3_db"] = db
    base = st.selectbox("Base", BASES, key="e3_db")
    if st.button("Estimer", type="primary"):
        if not sql.strip():
            st.warning("Saisir une requête SELECT.")
            return
        with st.spinner("EXPLAIN puis estimation par M3…"):
            st.session_state["e3_res"] = appel(client().estimate, sql, base)
    res = st.session_state.get("e3_res")
    if res:
        afficher_estimation(res)


def afficher_estimation(res: dict) -> None:
    fiable = res["fiable"]
    badge = ":green-background[Estimation fiable]" if fiable else (
        f":orange-background[{NON_FIABLE}]")  # fmt: skip
    st.markdown(f"#### Fiabilité : **{badge}**")
    if not fiable:
        st.warning(f"**{NON_FIABLE}** : {motif_non_fiable(res.get('avertissement'))}")
    a, b = st.columns(2)
    with a.container(border=True):
        st.metric("Temps estimé (M3)", f"environ {duree(res['temps_ms'])}")
    with b.container(border=True):
        st.metric("Fourchette (≈ 80 %)", f"{duree(res['bas_ms'])} à {duree(res['haut_ms'])}")
    cause = res["cause_estimee"]
    alerte = res.get("alerte_lente")
    if alerte:
        st.error(
            f"**{alerte['message']}** · cause probable ({alerte.get('modele', 'M1-est')}, "
            f"{SANS_EXECUTION}) : {cause_fr(alerte['cause_probable'])} "
            f"(confiance {pct(alerte['confiance'])})"
        )
    elif not fiable:
        # Jamais de message rassurant sur une estimation non fiable (Q17 : estimée sous le
        # seuil, mesurée à 16,6 s) : la borne haute ne permet pas de conclure.
        st.warning(f"**{ALERTE_NON_EVALUABLE}**")
    else:
        st.success(f"Pas d'alerte de lenteur : borne haute ≤ {fr(res['slow_ms'] / 1000)} s.")
    st.markdown(
        f"**{SANS_EXECUTION.capitalize()}** ({cause['modele']}) : "
        + etiquette(cause["cause"], cause["confiance"])
    )
    rp = res["resume_plan"]
    noeud = rp.get("noeud_le_plus_couteux") or {}
    rel = f" sur {noeud['relation']}" if noeud.get("relation") else ""
    st.markdown(
        f"**Plan estimé** (`{rp['mode']}`) : coût total {fr(rp['cout_total'])} · "
        f"lignes estimées {fr(rp['lignes_estimees'])} · nœud le plus coûteux "
        f"{md(noeud.get('type', '?') + rel)} (coût propre {fr(noeud.get('cout_propre'))})"
    )
    with st.expander("Limites de l'estimation"):
        for lim in res.get("limites", []):
            st.markdown(f"- {md(lim)}")


# ---------------------------------------------------------------- page Modèles


def page_modeles() -> None:
    st.title("Modèles")
    lignes, absents = metriques_modeles()
    for f in absents:
        st.warning(f"results/{f} absent")
    cartes = objectifs_l1(lignes)
    if cartes:
        st.subheader("Objectifs de L1 (6 gabarits mis de côté)")
        for debut in range(0, len(cartes), 3):
            for col, c in zip(st.columns(3), cartes[debut : debut + 3], strict=False):
                with col.container(border=True):
                    verdict = (":green-background[**✔ Atteint**]" if c["atteint"]
                               else ":red-background[**✘ Manqué**]")  # fmt: skip
                    st.markdown(f"**{c['modele']}** · {c['indicateur']}")
                    st.metric(f"Objectif : {c['objectif']}", c["valeur"])
                    st.markdown(verdict)
    m = matrice_confusion()
    if m is None:
        st.warning("results/m1_confusion.csv absent")
    else:
        st.subheader("Matrice de confusion de M1 (gabarits mis de côté)")
        st.caption(
            "Lignes : cause réelle ; colonnes : cause prédite. Chaque cellule donne l'effectif ; "
            "la teinte (du clair au bleu foncé) double la part de la ligne, la diagonale "
            "(bonnes réponses) est en gras. Source : results/m1_confusion.csv."
        )
        st.dataframe(style_matrice(m), use_container_width=True)
    with st.expander("Tableau détaillé des métriques", expanded=False):
        if lignes:
            st.dataframe(pd.DataFrame(lignes), hide_index=True, use_container_width=True)
        st.caption(
            "Valeurs lues dans results/m*_metrics.json (GroupKFold par gabarit, graine 42) ; "
            "date = dernière modification du fichier."
        )


# ---------------------------------------------------------------- navigation


def main() -> None:
    st.set_page_config(page_title="Agent d'optimisation PostgreSQL", layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)
    with st.sidebar:
        st.markdown("### Agent PostgreSQL")
        page = st.radio("Écran", PAGES, key="page", on_change=fermer_e2)
        db = st.selectbox("Base", BASES, key="db", on_change=fermer_e2)
        st.caption(f"API : {client().base_url}")
    entete(db)
    if page == PAGES[0]:
        if "e2" in st.session_state:
            ecran_e2(db, st.session_state["e2"])
        else:
            ecran_e1(db)
    elif page == PAGES[1]:
        ecran_e3(db)
    else:
        page_modeles()


main()
