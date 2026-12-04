"""T12 : interface Streamlit (livrable 3, section 3.3 : E1, E2, E3 et page « Modèles »).

Branchée uniquement sur l'API de T11 (API_URL, défaut http://127.0.0.1:8000) : aucune
connexion à la base. La page « Modèles » lit les fichiers versionnés results/m*_metrics.json.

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
    STATUT_PROPOSE,
    cause_fr,
    decisive,
    duree,
    etiquette,
    md,
    metriques_modeles,
    motif_non_fiable,
    plan_markdown,
    sql_extrait,
    tableau_candidats,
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


# ---------------------------------------------------------------- E1


def ecran_e1(db: str) -> None:
    st.title("Requêtes lentes")
    cles = st.session_state.setdefault("e1", {})
    rafraichir = st.button("Rafraîchir", help="Relit pg_stat_statements et recalcule les causes")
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
        "Tri par part du temps total décroissante ; le tableau triable est plus bas."
    )
    largeurs = [0.5, 4, 1, 1.3, 1.3, 1.6, 2.6, 1.2]
    entetes = ["#", "Requête", "Appels", "Moyen (ms)", "Total (s)", "Part du temps", "Cause", ""]
    for col, h in zip(st.columns(largeurs), entetes, strict=True):
        col.markdown(f"**{h}**")
    for i, r in enumerate(reqs, 1):
        c = st.columns(largeurs)
        c[0].write(i)
        nom = f"**{r['query_name']}** · " if r.get("query_name") else ""
        c[1].markdown(nom + sql_extrait(r["query"]))
        c[2].write(fr(r["calls"]))
        c[3].write(fr(r["mean_exec_time"], 1))
        c[4].write(fr(r["total_exec_time"] / 1000, 1))
        part = r.get("part_temps_total")
        if part is not None:
            c[5].progress(min(max(part, 0.0), 1.0), text=pct(part))
        c[6].markdown(etiquette(r.get("cause_estimee"), r.get("confiance")))
        c[6].caption(r["libelle"])
        c[7].button("Analyser", key=f"analyser_{r['queryid']}", on_click=ouvrir_e2,
                    args=(r["queryid"],))  # fmt: skip
    with st.expander("Tableau triable (clic sur l'en-tête)"):
        st.dataframe(
            pd.DataFrame(
                {
                    "queryid": [str(r["queryid"]) for r in reqs],
                    "requête": [r.get("query_name") or r["query"][:60] for r in reqs],
                    "appels": [r["calls"] for r in reqs],
                    "moyen (ms)": [r["mean_exec_time"] for r in reqs],
                    "total (s)": [r["total_exec_time"] / 1000 for r in reqs],
                    "part du temps (%)": [(r.get("part_temps_total") or 0) * 100 for r in reqs],
                    "cause estimée": [cause_fr(r.get("cause_estimee")) for r in reqs],
                    "confiance": [r.get("confiance") for r in reqs],
                }
            ),
            hide_index=True,
        )


# ---------------------------------------------------------------- E2


def ecran_e2(db: str, queryid: int) -> None:
    st.button("← Retour aux requêtes lentes", on_click=fermer_e2)
    st.title("Diagnostic et recommandation")
    cache = st.session_state.setdefault("e2_cache", {})
    if (db, queryid) not in cache:
        with st.spinner(
            "Plan, cause (M1), candidats (M2) et vérification HypoPG en cours : "
            f"jusqu'à 2 min (délai de l'interface : {TIMEOUT_RECOMMEND_S:.0f} s)…"
        ):
            res = appel(client().recommend, queryid, db)
        if res is None:
            return
        cache[(db, queryid)] = res
    res = cache[(db, queryid)]
    diag, plan = res["diagnostic"], res["plan"]

    gauche, droite = st.columns([1, 1])
    with gauche:
        st.subheader("Requête analysée")
        st.caption(f"queryid {queryid} · {res.get('source', '')} · base `{db}`")
        st.code(res["sql"], language="sql")
        st.subheader("Plan")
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
    with droite:
        with st.container(border=True):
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
        st.markdown("**Explication**")
        st.markdown("\n".join(f"- {md(ligne)}" for ligne in res.get("explication", [])))

    st.subheader("Recommandation")
    reco = res.get("recommandation")
    if not diag.get("recherche_index"):
        st.info(ligne_recommandation(diag, None))
    else:
        lignes = tableau_candidats(reco)
        if lignes:
            seuil = (reco or {}).get("seuil_gain_pct", 20)
            st.caption(f"Index vérifiés par HypoPG ; proposés si le gain vérifié dépasse "
                       f"{fr(seuil)} %.")  # fmt: skip
            st.dataframe(pd.DataFrame(lignes), hide_index=True)
        if not any(x["Statut"] == STATUT_PROPOSE for x in lignes):
            st.info(ligne_recommandation(diag, reco))
    script = res.get("script") or []
    if script:
        st.markdown("**Copier le script** (bouton de copie en haut à droite du bloc)")
        st.code("\n".join(script), language="sql")
        st.warning(AVERTISSEMENT_INDEX)


# ---------------------------------------------------------------- E3


def ecran_e3(db: str) -> None:
    st.title("Estimation avant exécution")
    st.caption(
        "Requête non exécutée : plan obtenu par `EXPLAIN` sans `ANALYZE`. "
        "Estimation valable pour la machine d'entraînement."
    )
    sql = st.text_area("Requête SELECT", height=200, key="e3_sql",
                       placeholder="SELECT … (une seule instruction SELECT)")  # fmt: skip
    base = st.selectbox("Base", BASES, index=BASES.index(db), key="e3_db")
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
    if not fiable:
        st.warning(f"**{NON_FIABLE}** : {motif_non_fiable(res.get('avertissement'))}")
    a, b = st.columns(2)
    a.metric("Temps estimé (M3)", f"environ {duree(res['temps_ms'])}")
    b.metric("Fourchette (≈ 80 %)", f"{duree(res['bas_ms'])} à {duree(res['haut_ms'])}")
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
    if lignes:
        st.dataframe(pd.DataFrame(lignes), hide_index=True)
    st.caption(
        "Valeurs lues dans results/m*_metrics.json (GroupKFold par gabarit, graine 42) ; "
        "date = dernière modification du fichier."
    )


# ---------------------------------------------------------------- navigation


def main() -> None:
    st.set_page_config(page_title="Agent d'optimisation PostgreSQL", layout="wide")
    with st.sidebar:
        st.markdown("### Agent PostgreSQL")
        page = st.radio("Écran", PAGES, key="page", on_change=fermer_e2)
        db = st.selectbox("Base", BASES, key="db", on_change=fermer_e2)
        st.caption(f"API : {client().base_url}")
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
