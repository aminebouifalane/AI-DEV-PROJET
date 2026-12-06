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
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:  # streamlit run ajoute src/ui au chemin, pas la racine
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from src.agent.explain import fr, ligne_recommandation, pct  # noqa: E402
from src.ui.client import TIMEOUT_RECOMMEND_S, ApiClient, ApiError  # noqa: E402
from src.ui.format import (  # noqa: E402
    SAISIE_LIBRE,
    STATUT_PROPOSE,
    bandeau_e2,
    cause_fr,
    decisive,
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
from src.ui.visuels import (  # noqa: E402
    ANALYSE,
    EN_VEILLE,
    INTERROMPU,
    TERMINE,
    TITRE_CHEMIN,
    barre_cout_html,
    barre_etat,
    carte_m3_html,
    chemin_html,
    css,
    etapes_agent,
    jauge_html,
    journal,
    journal_html,
    marque,
    nombre,
    temps,
    theme_actif,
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

# Thème : un seul bloc CSS, produit par src/ui/visuels.css() (UI_THEME=clair : thème T20).
THEME = theme_actif()


def client() -> ApiClient:
    """Client de l'API ; les tests en placent un simulé dans st.session_state['client']."""
    if "client" not in st.session_state:
        st.session_state["client"] = ApiClient()
    return st.session_state["client"]


def appel(fn, *args, **kwargs):
    """Appelle l'API ; en cas d'erreur, l'affiche et renvoie None. La barre d'état passe à
    « J'analyse… » pendant l'appel, puis à « Terminé » ou « Interrompu (erreur) »."""
    agent(ANALYSE)
    try:
        res = fn(*args, **kwargs)
    except ApiError as exc:
        agent(INTERROMPU)
        st.error(exc.message)
        return None
    agent(TERMINE)
    return res


def ouvrir_e2(queryid: int) -> None:
    st.session_state["e2"] = queryid


def fermer_e2() -> None:
    st.session_state.pop("e2", None)


# Zone de l'en-tête du rendu en cours : redessinée quand l'état de l'agent change.
_ENTETE: dict = {}


def sante() -> tuple[bool, str]:
    c = client()
    if hasattr(c, "health_detail"):
        return c.health_detail()
    ok = c.health()
    return ok, "" if ok else "/health ne répond pas « ok »"


def dessiner_entete() -> None:
    e = _ENTETE
    html = barre_etat(e["db"], e["ok"], e["detail"],
                      st.session_state.get("agent_etat", EN_VEILLE),
                      st.session_state.get("agent_maj"))  # fmt: skip
    e["zone"].markdown(html, unsafe_allow_html=True)


def agent(etat: str) -> None:
    """Change l'état affiché de l'agent ; l'heure est celle de la dernière réponse de l'API."""
    st.session_state["agent_etat"] = etat
    if etat != ANALYSE:
        st.session_state["agent_maj"] = datetime.now().strftime("%H:%M:%S")
    if _ENTETE:
        dessiner_entete()


def entete(db: str) -> None:
    ok, detail = sante()
    _ENTETE.clear()
    _ENTETE.update(db=db, ok=ok, detail=detail, zone=st.empty())
    dessiner_entete()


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
            "Requête": st.column_config.TextColumn("Requête", width="medium"),
            "Part du temps": st.column_config.ProgressColumn(
                "Part du temps total", min_value=0, max_value=100, format="%.1f %%"
            ),
            "Cause estimée (M1-est)": st.column_config.TextColumn(
                width="large", help="Cause estimée par M1-est sur le plan EXPLAIN seul"
            ),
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
    """/recommend sous st.status, avec le logo (antenne qui pulse) : l'API répond en une fois,
    les étapes sont affichées ensuite avec leurs vrais résultats (chemin_html)."""
    erreur = None
    with st.status(
        f"L'agent analyse la requête : jusqu'à 2 min (délai de l'interface : "
        f"{TIMEOUT_RECOMMEND_S:.0f} s)…",
        expanded=True,
    ) as statut:
        st.markdown(marque(56, analyse=True), unsafe_allow_html=True)
        agent(ANALYSE)
        try:
            res = client().recommend(queryid, db)
        except ApiError as exc:
            res, erreur = None, exc
        agent(TERMINE if erreur is None else INTERROMPU)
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
    st.caption(f"queryid {queryid} · {res.get('source', '')} · base `{db}`")
    st.markdown(
        f'<div class="ag-sous-titre">{TITRE_CHEMIN}</div>{chemin_html(etapes_agent(res))}',
        unsafe_allow_html=True,
    )

    for col, (libelle, valeur) in zip(st.columns(3), bandeau_e2(res), strict=True):
        with col.container(border=True):
            st.metric(libelle, valeur)

    e1 = st.session_state.get("e1", {}).get(db)
    n_lentes = len(e1["requetes"]) if e1 else None
    principal, colonne_journal = st.columns([3, 1], gap="medium")
    with colonne_journal:
        st.markdown(journal_html(journal(res, n_lentes)), unsafe_allow_html=True)
    with principal:
        details_e2(res)
    tableau_index_e2(res)


# En-têtes courts : le tableau tient sur la largeur de l'écran sans coupure à droite.
ENTETES_COURTS = {"Gain prédit M2 (%)": "Gain M2 (%)", "Gain vérifié HypoPG (%)": "Gain HypoPG (%)"}


def tableau_index_e2(res: dict) -> None:
    """Index candidats vérifiés par HypoPG, en pleine largeur sous les colonnes de E2."""
    if not res["diagnostic"].get("recherche_index"):
        return
    reco = res.get("recommandation")
    lignes = tableau_candidats(reco)
    if not lignes:
        return
    seuil = (reco or {}).get("seuil_gain_pct", 20)
    st.subheader("Index vérifiés par HypoPG")
    st.caption(
        f"Proposés si le gain vérifié dépasse {fr(seuil)} %. Ligne verte : proposé ; "
        "lignes grises : rejetés (statut écrit dans la colonne « Statut »)."
    )
    df = pd.DataFrame(lignes).rename(columns=ENTETES_COURTS)
    df = df[["Statut"] + [c for c in df.columns if c != "Statut"]]
    st.dataframe(style_candidats(df, THEME), hide_index=True, use_container_width=True)


def details_e2(res: dict) -> None:
    """Onglets de E2 (Recommandation, Diagnostic, Plan)."""
    diag, plan = res["diagnostic"], res["plan"]

    reco_tab, diag_tab, plan_tab = st.tabs(["Recommandation", "Diagnostic", "Plan"])

    with reco_tab:
        reco = res.get("recommandation")
        if not diag.get("recherche_index"):
            st.info(ligne_recommandation(diag, None))
        else:
            lignes = tableau_candidats(reco)
            verifies = (reco or {}).get("verifies") or []
            if verifies:
                best = max(verifies, key=lambda v: v["gain_pct"])
                propose = best["ddl"] in {p["ddl"] for p in (reco or {}).get("proposes", [])}
                quoi = "Index proposé" if propose else "Meilleur index testé, non proposé"
                st.markdown(
                    barre_cout_html(best.get("cout_avant"), best.get("cout_apres"),
                                    best.get("gain_pct"), f"{quoi} : {best['ddl']}"),
                    unsafe_allow_html=True,
                )  # fmt: skip
            if lignes:
                st.caption("Tous les index vérifiés par HypoPG : tableau sous le journal.")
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
            st.markdown(jauge_html(diag.get("confiance"), f"Confiance de {diag['modele']}"),
                        unsafe_allow_html=True)  # fmt: skip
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
            st.markdown(f"Mode `{plan['mode']}` · temps d'exécution mesuré : **{temps(mesure)}**")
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
    cause = res["cause_estimee"]
    a, b = st.columns(2)
    a.markdown(carte_m3_html(res), unsafe_allow_html=True)
    b.markdown(
        '<div class="ag-carte">'
        + jauge_html(cause.get("confiance"), f"Confiance de {cause.get('modele', 'M1-est')}")
        + "</div>",
        unsafe_allow_html=True,
    )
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
        f"**Plan estimé** (`{rp['mode']}`) : coût total {nombre(rp.get('cout_total'))} · "
        f"lignes estimées {nombre(rp.get('lignes_estimees'))} · nœud le plus coûteux "
        f"{md(noeud.get('type', '—') + rel)} (coût propre {nombre(noeud.get('cout_propre'))})"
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
            "la teinte, plus soutenue quand la part de la ligne est forte, double cet "
            "effectif ; la diagonale "
            "(bonnes réponses) est en gras. Source : results/m1_confusion.csv."
        )
        st.dataframe(style_matrice(m, THEME), use_container_width=True)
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
    st.markdown(css(THEME), unsafe_allow_html=True)
    with st.sidebar:
        st.markdown(marque(56), unsafe_allow_html=True)
        page = st.radio("Écran", PAGES, key="page", on_change=fermer_e2)
        db = st.selectbox("Base", BASES, key="db", on_change=fermer_e2)
        st.caption(f"API : {client().base_url}")
    # E3 porte sur sa propre base (liste « Base » de l'écran) : l'en-tête affiche celle-là.
    entete(st.session_state.get("e3_db", db) if page == PAGES[1] else db)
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
