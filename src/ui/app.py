"""T12 : interface Streamlit (livrable 3, section 3.3 : E1, E2, E3 et page « Modèles »).
T20, T21, T23 : mise en forme (thème, verdict, tableaux), même logique.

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

import streamlit as st  # noqa: E402

from src.agent.explain import fr, ligne_recommandation, pct  # noqa: E402
from src.ui.client import TIMEOUT_RECOMMEND_S, ApiClient, ApiError  # noqa: E402
from src.ui.format import (  # noqa: E402
    N_REQUETES,
    SAISIE_LIBRE,
    bilan_objectifs,
    cause_fr,
    date_fr,
    decisive,
    exemples_e3,
    faits_e2,
    insecable,
    matrice_confusion,
    md,
    metriques_modeles,
    motif_non_fiable,
    nom_court,
    nom_requete,
    resume_e1,
    style_e1,
    tableau_candidats,
    tableau_e1,
)
from src.ui.visuels import (  # noqa: E402
    ANALYSE,
    EN_VEILLE,
    INTERROMPU,
    TERMINE,
    attente_html,
    barre_etat,
    candidats_html,
    carte_m3_html,
    cartes_html,
    css,
    etapes_agent,
    etapes_html,
    faits_html,
    jauge_html,
    journal,
    journal_html,
    marque,
    matrice_html,
    modeles_html,
    nombre,
    plan_html,
    theme_actif,
    verdict_html,
    vide_html,
)

PAGES = ("Requêtes lentes", "Estimation", "Modèles")
BASES = ("tpch", "tpch_sf01")
PESE = "Caractéristiques qui ont le plus pesé"  # ligne_decisives (src/agent/explain.py)
NON_FIABLE = "Estimation non fiable"
ALERTE_NON_EVALUABLE = "Alerte de lenteur non évaluable : estimation non fiable."
AVERTISSEMENT_INDEX = (
    "À appliquer par un humain, de préférence avec `CREATE INDEX CONCURRENTLY`. Le gain affiché "
    "est un gain de coût estimé par l'optimiseur, pas un gain de temps garanti."
)

# Thème : un seul bloc CSS, produit par src/ui/visuels.css() (UI_THEME=clair : thème de secours).
THEME = theme_actif()


def afficher(html: str) -> None:
    st.markdown(html, unsafe_allow_html=True)


def client() -> ApiClient:
    """Client de l'API ; les tests en placent un simulé dans st.session_state['client']."""
    if "client" not in st.session_state:
        st.session_state["client"] = ApiClient()
    return st.session_state["client"]


def retenir(cle: str, defaut: object) -> None:
    """Streamlit oublie la valeur d'un champ dès qu'il n'est plus affiché : on la garde, pour
    retrouver l'écran tel qu'on l'a quitté. À appeler juste avant de dessiner le champ."""
    if cle not in st.session_state:
        st.session_state[cle] = st.session_state.get(f"_memo_{cle}", defaut)
    st.session_state[f"_memo_{cle}"] = st.session_state[cle]


def ouvrir_e2(queryid: int) -> None:
    st.session_state["e2"] = queryid


def fermer_e2() -> None:
    st.session_state.pop("e2", None)


# ---------------------------------------------------------------- ligne d'état et logo

# Zones du rendu en cours : redessinées quand l'état de l'agent change.
_ETAT: dict = {}


def sante() -> tuple[bool, str]:
    c = client()
    if hasattr(c, "health_detail"):
        return c.health_detail()
    ok = c.health()
    return ok, "" if ok else "/health ne répond pas « ok »"


def dessiner_etat() -> None:
    etat = st.session_state.get("agent_etat", EN_VEILLE)
    _ETAT["logo"].markdown(marque(36, analyse=etat == ANALYSE), unsafe_allow_html=True)
    _ETAT["barre"].markdown(
        barre_etat(_ETAT["db"], _ETAT["ok"], _ETAT["detail"], etat,
                   st.session_state.get("agent_maj"), _ETAT.get("releve")),
        unsafe_allow_html=True,
    )  # fmt: skip


def agent(etat: str) -> None:
    """Change l'état affiché de l'agent ; l'heure est celle de la fin de l'analyse."""
    st.session_state["agent_etat"] = etat
    if etat != ANALYSE:
        st.session_state["agent_maj"] = datetime.now().strftime("%H:%M")
    dessiner_etat()


def analyser(fn, *args) -> tuple[dict | None, str]:
    """Appel à l'API qui fait travailler l'agent : (réponse, "") ou (None, message d'erreur)."""
    agent(ANALYSE)
    try:
        res = fn(*args)
    except ApiError as exc:
        agent(INTERROMPU)
        return None, exc.message
    agent(TERMINE)
    return res, ""


# ---------------------------------------------------------------- E1


def ecran_e1(db: str) -> None:
    titre, action = st.columns([5, 1], vertical_alignment="center")
    titre.title("Requêtes lentes", anchor=False)
    cles = st.session_state.setdefault("e1", {})
    rafraichir = action.button(
        "Rafraîchir",
        help="Relit pg_stat_statements et recalcule les causes",
        use_container_width=True,
    )
    if rafraichir or db not in cles:
        try:
            with st.spinner("Lecture de pg_stat_statements…"):
                cles[db] = client().slow_queries(db, N_REQUETES, refresh=rafraichir)
        except ApiError as exc:
            if _ETAT["ok"]:  # sinon la ligne d'état donne déjà ce message
                st.error(exc.message)
            if db not in cles:
                afficher(
                    vide_html(
                        "La liste des requêtes n'a pas pu être lue",
                        "L'API ou la base ne répond pas.",
                        "Vérifier que les services sont démarrés, puis cliquer sur « Rafraîchir ».",
                    )
                )
                return
    res = cles[db]
    _ETAT["releve"] = date_fr(res["rafraichi_le"])
    dessiner_etat()
    reqs = sorted(res["requetes"], key=lambda r: r.get("part_temps_total") or 0, reverse=True)
    if not reqs:
        afficher(
            vide_html(
                f"Aucune requête enregistrée sur {db}",
                "PostgreSQL n'a encore compté aucune requête sur cette base. C'est normal après "
                "une remise à zéro des statistiques ou un arrêt brutal du serveur.",
                "Utiliser l'application ou lancer quelques requêtes sur cette base, puis cliquer "
                "sur « Rafraîchir ».",
            )
        )
        return
    afficher(cartes_html(resume_e1(reqs)))
    event = st.dataframe(
        style_e1(tableau_e1(reqs)),
        hide_index=True,
        use_container_width=True,
        height=402,  # 10 lignes et demie : la ligne coupée montre que la liste continue
        on_select="rerun",
        selection_mode="single-row",
        key=f"e1_table_{db}",
        column_config={
            "#": st.column_config.NumberColumn(width=40),
            "Requête": st.column_config.TextColumn(width=80),
            "Part du temps": st.column_config.NumberColumn(
                width=110, help="Part du temps total de la base"
            ),
            "Moyen (ms)": st.column_config.NumberColumn(width=100),
            "Total (s)": st.column_config.NumberColumn(width=85),
            "Appels": st.column_config.NumberColumn(width=75),
            "Cause estimée": st.column_config.TextColumn(
                width=250, help="Estimée par M1-est sur le plan EXPLAIN, sans exécution"
            ),
            "Confiance": st.column_config.NumberColumn(width=90),
            "SQL": st.column_config.TextColumn(width=420),
        },
    )
    ids = [r["queryid"] for r in reqs]
    par_id = {r["queryid"]: r for r in reqs}
    # La ligne cochée alimente la liste « Requête sélectionnée » (seulement quand la
    # sélection du tableau change, pour ne pas écraser un choix fait dans la liste).
    lignes = list(getattr(getattr(event, "selection", None), "rows", []) or [])
    if lignes != st.session_state.get("_e1_sel_prec"):
        st.session_state["_e1_sel_prec"] = lignes
        if lignes and lignes[0] < len(ids):
            st.session_state["e1_choix"] = ids[lignes[0]]
    if st.session_state.get("e1_choix") not in ids:
        st.session_state.pop("e1_choix", None)
    choix_col, bouton_col = st.columns([5, 1], vertical_alignment="bottom")
    choix = choix_col.selectbox(
        "Requête à analyser (cocher une ligne du tableau ou choisir ici)",
        ids,
        format_func=lambda i: nom_requete(par_id[i]),
        key="e1_choix",
    )
    bouton_col.button("Analyser", type="primary", on_click=ouvrir_e2, args=(choix,),
                      use_container_width=True)  # fmt: skip
    r = par_id[choix]
    if r.get("cause_estimee") is None and r.get("libelle"):
        st.caption(md(f"Cause non calculée : {r['libelle']}"))
    st.code(r["query"], language="sql")


# ---------------------------------------------------------------- E2


def ecran_e2(db: str, queryid: int) -> None:
    connues = (st.session_state.get("e1", {}).get(db) or {}).get("requetes", [])
    nom = next((nom_court(r) for r in connues if r["queryid"] == queryid), str(queryid))
    titre, action = st.columns([4, 1], vertical_alignment="center")
    titre.title(f"Analyse de {nom}", anchor=False)
    action.button("← Requêtes lentes", on_click=fermer_e2, use_container_width=True)
    cache = st.session_state.setdefault("e2_cache", {})
    if (db, queryid) not in cache:
        zone = st.empty()
        zone.markdown(attente_html(nom, TIMEOUT_RECOMMEND_S), unsafe_allow_html=True)
        res, erreur = analyser(client().recommend, queryid, db)
        zone.empty()
        if res is None:
            st.error(erreur)
            st.button("Relancer l'analyse", type="primary")
            return
        cache[(db, queryid)] = res
    res = cache[(db, queryid)]
    diag, reco = res["diagnostic"], res.get("recommandation")

    with st.container(border=True):
        gauche, droite = st.columns(2, gap="large", vertical_alignment="center")
        with gauche:
            afficher(verdict_html(res, ligne_recommandation(diag, reco)))
        with droite:
            afficher(faits_html(faits_e2(res)))
            script = res.get("script") or []
            if script:
                st.code("\n".join(script), language="sql", wrap_lines=True)
                st.caption(AVERTISSEMENT_INDEX)

    afficher(etapes_html(etapes_agent(res)))
    onglets = st.tabs(["Recommandation", "Diagnostic", "Plan", "Journal"])
    with onglets[0]:
        onglet_recommandation(res)
    with onglets[1]:
        onglet_diagnostic(res)
    with onglets[2]:
        onglet_plan(res)
    with onglets[3]:
        afficher(journal_html(journal(res, len(connues) or None)))
    st.caption(f"`queryid {queryid}` · {md(res.get('source', ''))}")


def onglet_recommandation(res: dict) -> None:
    diag, reco = res["diagnostic"], res.get("recommandation")
    candidats = tableau_candidats(reco)
    if not candidats:
        st.info(ligne_recommandation(diag, reco))
        return
    afficher(candidats_html(candidats))
    seuil = fr((reco or {}).get("seuil_gain_pct", 20))
    st.caption(
        insecable(
            f"Un index est proposé si HypoPG vérifie un gain de plus de {seuil} %. "
            "« Hors domaine » : M2 n'a pas appris ce type d'index, HypoPG le teste quand même."
        )
    )


def onglet_diagnostic(res: dict) -> None:
    diag, plan = res["diagnostic"], res["plan"]
    explication = res.get("explication", [])
    gauche, droite = st.columns(2, gap="large")
    with gauche:
        titre = "Cause prédite" if plan.get("execute") else "Cause estimée sans exécution"
        st.subheader(f"{titre} : {cause_fr(diag['cause'])}", anchor=False)
        afficher(jauge_html(diag.get("confiance"), f"Confiance de {diag['modele']}"))
        if not plan.get("execute"):
            st.warning(
                f"**Cause estimée sans exécution** ({diag['modele']}) : la requête n'a pas été "
                "exécutée, aucune valeur mesurée n'est disponible."
            )
        if diag.get("hors_domaine"):
            st.warning(f"Hors domaine : {diag['hors_domaine']}")
        decisives = diag.get("decisives", [])
        if decisives:
            st.subheader("Ce qui a le plus pesé", anchor=False)
            afficher(faits_html([decisive(d) for d in decisives]))
    with droite:
        st.subheader("Explication", anchor=False)
        # Les caractéristiques décisives sont déjà à gauche : pas deux fois à l'écran.
        st.markdown(
            "\n".join(f"- {md(insecable(x))}" for x in explication if not x.startswith(PESE))
        )
        regles = diag.get("regles") or {}
        if regles and not any(x.startswith("Second avis") for x in explication):
            st.caption(
                f"Second avis (règles) : {cause_fr(regles.get('cause'))}, "
                f"{md(regles.get('justification', ''))}"
            )


def onglet_plan(res: dict) -> None:
    plan = res["plan"]
    if plan.get("execute"):
        st.caption(f"Plan obtenu par `{plan['mode']}` : la requête a été exécutée.")
    else:
        st.warning(
            f"Plan estimé, requête non exécutée (`{plan['mode']}`)"
            + (f" : {plan['repli']}" if plan.get("repli") else "")
        )
    if plan.get("json"):
        afficher(plan_html(plan["json"]))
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
    st.title("Estimation avant exécution", anchor=False)
    saisie, resultat = st.columns([1, 1], gap="large")
    with saisie:
        retenir("e3_exemple", SAISIE_LIBRE)
        st.selectbox(
            "Partir d'un exemple",
            [SAISIE_LIBRE] + [e["label"] for e in _exemples()],
            key="e3_exemple",
            on_change=charger_exemple,
        )
        retenir("e3_sql", "")
        sql = st.text_area("Requête SELECT", height=330, key="e3_sql",
                           placeholder="SELECT … (une seule instruction)")  # fmt: skip
        base_col, bouton_col = st.columns([2, 1], vertical_alignment="bottom")
        retenir("e3_db", db)
        base = base_col.selectbox("Base", BASES, key="e3_db")
        estimer = bouton_col.button("Estimer", type="primary", use_container_width=True)
        st.caption(
            "Requête non exécutée : M3 lit le plan de `EXPLAIN`. Les temps valent pour la "
            "machine d'entraînement."
        )
    with resultat:
        if estimer and not sql.strip():
            st.warning("Saisir une requête SELECT, ou partir d'un exemple.")
        elif estimer:
            with st.spinner("Estimation en cours…"):
                res, erreur = analyser(client().estimate, sql, base)
            st.session_state["e3_res"] = (res, sql, base) if res else None
            if erreur:
                st.error(erreur)
                return
        garde = st.session_state.get("e3_res")
        if garde:
            afficher_estimation(*garde, a_jour=(garde[1:] == (sql, base)))
        else:
            afficher(
                vide_html(
                    "Aucune estimation pour l'instant",
                    "L'agent prévoit le temps d'une requête avant de la lancer, et signale les "
                    "requêtes qui risquent d'être lentes.",
                    "Écrire une requête SELECT ou choisir un exemple, puis cliquer sur "
                    "« Estimer ».",
                )
            )


def afficher_estimation(res: dict, sql: str, base: str, a_jour: bool) -> None:
    if not a_jour:
        st.info("La requête ou la base a changé : cliquer sur « Estimer » pour mettre à jour.")
    fiable, alerte, cause = res["fiable"], res.get("alerte_lente"), res["cause_estimee"]
    afficher(carte_m3_html(res))
    if not fiable:
        # Jamais de message rassurant sur une estimation non fiable (Q17 : estimée sous le
        # seuil, mesurée à 16,6 s) : la borne haute ne permet pas de conclure.
        suite = "" if alerte else f"\n\n{ALERTE_NON_EVALUABLE}"
        st.warning(f"**{NON_FIABLE}** : {motif_non_fiable(res.get('avertissement'))}{suite}")
    if alerte:
        message = alerte["message"]
        st.error(
            f"**{message[:1].upper()}{message[1:]}** · cause probable "
            f"({alerte.get('modele', 'M1-est')}) : {cause_fr(alerte['cause_probable'])} "
            f"(confiance {insecable(pct(alerte['confiance']))})"
        )
    elif fiable:
        seuil = fr(res["slow_ms"] / 1000)
        st.success(
            insecable(f"Pas d'alerte de lenteur : même la borne haute reste sous {seuil} s.")
        )
    st.subheader(f"Cause estimée sans exécution : {cause_fr(cause['cause'])}", anchor=False)
    afficher(jauge_html(cause.get("confiance"), f"Confiance de {cause.get('modele', 'M1-est')}"))
    rp = res["resume_plan"]
    noeud = rp.get("noeud_le_plus_couteux") or {}
    rel = f" sur {noeud['relation']}" if noeud.get("relation") else ""
    st.subheader("Plan estimé", anchor=False)
    afficher(
        faits_html(
            [
                ("Coût total", nombre(rp.get("cout_total"))),
                ("Lignes en sortie", nombre(rp.get("lignes_estimees"))),
                ("Nœud le plus coûteux", f"{noeud.get('type', '—')}{rel}"),
                ("Coût de ce nœud", nombre(noeud.get("cout_propre"))),
            ]
        )
    )
    with st.expander(f"Requête estimée (SQL, base {base})"):
        st.code(sql, language="sql")
    if res.get("limites"):
        with st.expander("Limites de l'estimation"):
            st.markdown("\n".join(f"- {md(insecable(x))}" for x in res["limites"]))


# ---------------------------------------------------------------- page Modèles


def page_modeles() -> None:
    st.title("Modèles", anchor=False)
    lignes, absents = metriques_modeles()
    if lignes:
        st.markdown(bilan_objectifs(lignes))
        afficher(modeles_html(lignes))
        st.caption(
            "Mesuré sur les 6 gabarits de requêtes mis de côté, jamais vus à l'entraînement. "
            "« Entraînement / test » : nombre d'exemples."
        )
    if absents:
        afficher(
            vide_html(
                "Métriques incomplètes",
                f"Fichiers introuvables dans le dossier results : {', '.join(absents)}.",
                "Réentraîner les modèles concernés ou restaurer ces fichiers, puis recharger "
                "la page.",
            )
        )
    m = matrice_confusion()
    st.subheader("Matrice de confusion de M1", anchor=False)
    if m is None:
        afficher(
            vide_html(
                "Matrice indisponible",
                "Le fichier results/m1_confusion.csv est introuvable ou vide.",
                "Réentraîner M1 ou restaurer ce fichier, puis recharger la page.",
            )
        )
        return
    afficher(matrice_html(m, THEME))
    st.caption(
        "Lignes : cause réelle. Colonnes : cause prédite. La diagonale, en gras, compte les "
        "bonnes réponses ; la teinte suit la part de la ligne."
    )


# ---------------------------------------------------------------- navigation


def main() -> None:
    st.set_page_config(page_title="Agent PostgreSQL", layout="wide")
    afficher(css(THEME))
    with st.sidebar:
        logo = st.empty()
        page = st.radio("Écran", PAGES, key="page", on_change=fermer_e2,
                        label_visibility="collapsed")  # fmt: skip
        if page == PAGES[0]:  # E3 a sa propre liste « Base » ; « Modèles » ne dépend pas d'une base
            retenir("db", BASES[0])
            st.selectbox("Base", BASES, key="db", on_change=fermer_e2)
    db = st.session_state.get("db", st.session_state.get("_memo_db", BASES[0]))
    base_e3 = st.session_state.get("e3_db", st.session_state.get("_memo_e3_db", db))
    bases = {PAGES[0]: db, PAGES[1]: base_e3, PAGES[2]: None}
    ok, detail = sante()
    _ETAT.clear()
    _ETAT.update(db=bases[page], ok=ok, detail=detail, logo=logo, barre=st.empty())
    dessiner_etat()
    if page == PAGES[1]:
        ecran_e3(db)
    elif page == PAGES[2]:
        page_modeles()
    elif "e2" in st.session_state:
        ecran_e2(db, st.session_state["e2"])
    else:
        ecran_e1(db)


main()
