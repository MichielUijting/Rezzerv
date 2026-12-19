from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import inspect, text


def _database_engine():
    """Import the database only for SQL-backed taxonomy operations.

    Historical stock evidence and seed-only food inference must not initialize
    the database or create local filesystem paths as an import side effect.
    """
    from app.db import engine
    return engine


TAXONOMY_SEED_PATH = Path(__file__).resolve().parents[1] / "data" / "product_taxonomy_seed.json"

_REQUIRED_COLUMNS: dict[str, set[str]] = {
    "product_taxonomy": {
        "intent_key",
        "canonical_name",
        "category",
        "product_type",
        "parent_intent_key",
        "default_base_unit",
        "is_active",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
    },
    "product_taxonomy_synonyms": {
        "id",
        "intent_key",
        "synonym",
        "normalized_synonym",
        "priority",
        "is_active",
        "source",
    },
    "retailer_receipt_terms": {
        "id",
        "retailer_code",
        "receipt_term",
        "normalized_receipt_term",
        "normalized_term",
        "intent_key",
        "confidence",
        "is_active",
        "source",
    },
}

_REQUIRED_INDEXES: dict[str, tuple[str, tuple[str, ...], bool]] = {
    "ux_product_taxonomy_intent_key": ("product_taxonomy", ("intent_key",), True),
    "idx_product_taxonomy_synonyms_norm": (
        "product_taxonomy_synonyms",
        ("normalized_synonym",),
        False,
    ),
    "idx_product_taxonomy_synonyms_intent": (
        "product_taxonomy_synonyms",
        ("intent_key",),
        False,
    ),
    "idx_retailer_receipt_terms_norm": (
        "retailer_receipt_terms",
        ("retailer_code", "normalized_receipt_term"),
        False,
    ),
    "idx_retailer_receipt_terms_intent": (
        "retailer_receipt_terms",
        ("intent_key",),
        False,
    ),
}


def normalize_taxonomy_text(value: str | None) -> str:
    normalized = str(value or "").strip().lower()
    normalized = normalized.replace(".", " ")
    normalized = normalized.replace("-", " ")
    normalized = re.sub(r"[^a-z0-9áéíóúàèìòùäëïöüâêîôûçñ\s]+", " ", normalized, flags=re.IGNORECASE)
    return " ".join(normalized.split())


def contains_taxonomy_term(normalized_text: str, normalized_term: str) -> bool:
    if not normalized_text or not normalized_term:
        return False

    text_tokens = normalized_text.split()
    term_tokens = normalized_term.split()

    if len(term_tokens) == 1:
        term = term_tokens[0]
        return term in text_tokens or normalized_text == term

    for index in range(0, len(text_tokens) - len(term_tokens) + 1):
        if text_tokens[index:index + len(term_tokens)] == term_tokens:
            return True

    return False


def _seed_payload() -> dict[str, Any]:
    if not TAXONOMY_SEED_PATH.exists():
        return {"taxonomy": [], "retailer_receipt_terms": [], "product_variant_terms": []}
    return json.loads(TAXONOMY_SEED_PATH.read_text(encoding="utf-8"))


def ensure_product_taxonomy_schema() -> None:
    """Validate the Alembic-owned taxonomy schema without mutating it."""
    with _database_engine().connect() as conn:
        inspector = inspect(conn)
        for table_name, required_columns in _REQUIRED_COLUMNS.items():
            if not inspector.has_table(table_name):
                raise RuntimeError(
                    f"Canonical product taxonomy schema ontbreekt: tabel {table_name}. "
                    "Voer Alembic migrations uit met MIGRATION_DATABASE_URL."
                )
            actual_columns = {
                str(column.get("name") or "")
                for column in inspector.get_columns(table_name)
            }
            missing = required_columns - actual_columns
            if missing:
                raise RuntimeError(
                    f"Canonical product taxonomy schema wijkt af: {table_name} mist "
                    f"{sorted(missing)}. Voer Alembic migrations uit."
                )

        for index_name, (table_name, expected_columns, expected_unique) in _REQUIRED_INDEXES.items():
            indexes = {
                str(index.get("name") or ""): index
                for index in inspector.get_indexes(table_name)
            }
            index = indexes.get(index_name)
            actual_columns = tuple(
                str(column or "") for column in ((index or {}).get("column_names") or ())
            )
            if (
                index is None
                or actual_columns != expected_columns
                or bool(index.get("unique")) != expected_unique
            ):
                raise RuntimeError(
                    f"Canonical product taxonomy index wijkt af: {index_name}; "
                    f"expected={expected_columns!r}/{expected_unique}, "
                    f"actual={actual_columns!r}/{bool((index or {}).get('unique'))}."
                )


def _upsert_taxonomy_row(conn, row: dict[str, Any]) -> None:
    conn.execute(
        text(
            """
            INSERT INTO product_taxonomy (
                intent_key, canonical_name, category, product_type, parent_intent_key,
                is_active, created_by, updated_by
            ) VALUES (
                :intent_key, :canonical_name, :category, :product_type, :parent_intent_key,
                1, :created_by, :updated_by
            )
            ON CONFLICT (intent_key) DO UPDATE SET
                canonical_name = excluded.canonical_name,
                category = excluded.category,
                product_type = excluded.product_type,
                parent_intent_key = excluded.parent_intent_key,
                is_active = 1,
                updated_by = excluded.updated_by
            """
        ),
        row,
    )


def _upsert_synonym_row(conn, row: dict[str, Any]) -> None:
    conn.execute(
        text(
            """
            INSERT INTO product_taxonomy_synonyms (
                id, intent_key, synonym, normalized_synonym, priority, is_active, source
            ) VALUES (
                :id, :intent_key, :synonym, :normalized_synonym, :priority, 1, :source
            )
            ON CONFLICT (id) DO UPDATE SET
                synonym = excluded.synonym,
                normalized_synonym = excluded.normalized_synonym,
                priority = excluded.priority,
                is_active = 1,
                source = excluded.source
            """
        ),
        row,
    )


def _upsert_retailer_term_row(conn, row: dict[str, Any]) -> None:
    conn.execute(
        text(
            """
            INSERT INTO retailer_receipt_terms (
                id, retailer_code, receipt_term, normalized_receipt_term, normalized_term,
                intent_key, confidence, is_active, source
            ) VALUES (
                :id, :retailer_code, :receipt_term, :normalized_receipt_term, :normalized_term,
                :intent_key, :confidence, 1, :source
            )
            ON CONFLICT (id) DO UPDATE SET
                receipt_term = excluded.receipt_term,
                normalized_receipt_term = excluded.normalized_receipt_term,
                normalized_term = excluded.normalized_term,
                intent_key = excluded.intent_key,
                confidence = excluded.confidence,
                is_active = 1,
                source = excluded.source
            """
        ),
        row,
    )


def ensure_product_taxonomy_seeded() -> dict[str, Any]:
    ensure_product_taxonomy_schema()
    payload = _seed_payload()
    taxonomy_rows = payload.get("taxonomy") or []
    retailer_rows = payload.get("retailer_receipt_terms") or []

    inserted_taxonomy = 0
    inserted_synonyms = 0
    inserted_retailer_terms = 0

    with _database_engine().begin() as conn:
        for item in taxonomy_rows:
            intent_key = str(item.get("intent_key") or "").strip()
            if not intent_key:
                continue
            taxonomy_row = {
                "intent_key": intent_key,
                "canonical_name": str(item.get("canonical_name") or intent_key).strip(),
                "category": str(item.get("category") or "").strip(),
                "product_type": str(item.get("product_type") or "").strip(),
                "parent_intent_key": str(item.get("parent_intent_key") or "").strip() or None,
                "created_by": "m2c2i9_seed",
                "updated_by": "m2c2i9_seed",
            }
            _upsert_taxonomy_row(conn, taxonomy_row)
            inserted_taxonomy += 1

            terms = [taxonomy_row["canonical_name"], *(item.get("synonyms") or [])]
            seen_terms: set[str] = set()
            for priority_offset, synonym in enumerate(terms):
                synonym_text = str(synonym or "").strip()
                normalized = normalize_taxonomy_text(synonym_text)
                if not normalized or normalized in seen_terms:
                    continue
                seen_terms.add(normalized)
                synonym_row = {
                    "id": f"{intent_key}:{normalized}",
                    "intent_key": intent_key,
                    "synonym": synonym_text,
                    "normalized_synonym": normalized,
                    "priority": max(1, 1000 - priority_offset),
                    "source": "m2c2i9_seed",
                }
                _upsert_synonym_row(conn, synonym_row)
                inserted_synonyms += 1

        for item in retailer_rows:
            retailer_code = normalize_taxonomy_text(item.get("retailer_code"))
            receipt_term = str(item.get("receipt_term") or "").strip()
            normalized_receipt_term = normalize_taxonomy_text(receipt_term)
            intent_key = str(item.get("intent_key") or "").strip()
            if not retailer_code or not normalized_receipt_term or not intent_key:
                continue
            row = {
                "id": f"{retailer_code}:{normalized_receipt_term}:{intent_key}",
                "retailer_code": retailer_code,
                "receipt_term": receipt_term,
                "normalized_receipt_term": normalized_receipt_term,
                "normalized_term": normalize_taxonomy_text(item.get("normalized_term")),
                "intent_key": intent_key,
                "confidence": float(item.get("confidence") or 1.0),
                "source": str(item.get("source") or "m2c2i9_seed"),
            }
            _upsert_retailer_term_row(conn, row)
            inserted_retailer_terms += 1

    load_taxonomy_rules.cache_clear()
    load_taxonomy_metadata.cache_clear()
    load_gpc_candidate_terms.cache_clear()
    load_product_variant_terms.cache_clear()
    return {
        "ok": True,
        "taxonomy_rows": inserted_taxonomy,
        "synonym_rows": inserted_synonyms,
        "retailer_receipt_term_rows": inserted_retailer_terms,
    }


# The public, versioned product taxonomy already describes food categories.
# Keep the article-consumable inference read-only: unlike the regular taxonomy
# loader this helper never opens a database connection or seeds shared tables.
# Exact legacy food labels are preserved here, in the existing consumable
# authority, instead of duplicating a keyword matcher in the stock service.
# An exact legacy label is a food hint, never Catalogus identity proof.
_CONSUMABLE_EXACT_LEGACY_NAMES = frozenset({
    "tomaten", "spaghetti", "koffie", "melk", "banaan",
    "volkoren pasta", "mosterd", "halfvolle melk", "appelsap",
    "pindakaas", "tomatenblokjes", "pasta",
    # Exact, unambiguous food descriptions only. Never promote a brand,
    # incomplete generic label or arbitrary substring to product evidence.
    "aardappelen", "aubergine", "ah aubergine", "avocado",
    "boerenkool", "granaatappel", "ijsbergsla", "veldsla",
    "witlof", "mandarijnen", "knoflook", "paprika mix",
    "passievrucht", "peterselie", "sjalotten", "bio citroen",
    "bio peterselie", "ah veldsla", "ah wortelen", "ah elstar",
    "ah zalmfilet", "ah boter", "ah slagroom", "ah cake",
    "ah koekjes", "ah cervelaat", "ah rosbief", "ah chipolata",
    "cervelaat", "fricandeau", "mortadella", "prosciutto",
    "fuet extra", "kipblokjes", "kipfiletblok", "kipfiletblokjes bl",
    "kipfiletreepjes bl", "fusilli", "tagliatelle", "ah macaroni",
    "ah noedels", "focaccia", "kersen cake", "kersencake",
    "cheesecake", "tarwebloem", "tomatenpuree", "pastasaus",
    "kappertjes", "kruidenboter", "tonijnsalade", "mini mozzarella",
    "volle weidemelk hou", "volle weidemelk houd", "witte bollen", "zuurkool",
    "hutspot", "ribbelchips", "groentebouillonblokjes", "ah roomboter gezouten in kuip",
    # Further exact, ordinary food vocabulary; no brand-only or ambiguous labels.
    "aardappelpartjes", "aardbei ned", "aardbeien", "abrikozen",
    "abrikozenjam", "agavesiroop", "ah andijvie", "ah appelmoes",
    "ah atjar", "ah augurken", "ah bakmeel", "ah basilicum",
    "ah beenham", "ah bieslook", "ah bimi", "ah biogember",
    "ah bloemkool", "ah boontjes", "ah bospeen", "ah bramen",
    "ah cake mix", "ah cakerol", "ah camembert", "ah chutney",
    "ah citroen", "ah crackers", "ah croissant", "ah croutons",
    "ah cupcake", "ah cupcakes", "ah dille", "ah dressing",
    "ah drop", "ah farfalle", "ah feta", "ah friet",
    "ah garnalen", "ah grillworst", "ah halvarine", "ah hamburger",
    "ah kiphaasje", "ah kipspies", "ah knakworst", "ah koekstuk",
    "ah koffiecup", "ah kokosmelk", "ah krieltjes", "ah krulsla",
    "ah macadamia", "ah mais", "ah mandarijn", "ah mango",
    "ah marmelade", "ah meringue", "ah mineraalw", "ah olijven",
    "ah pangasius", "ah pastasaus", "ah pesto", "ah pinda s",
    "ah ragout", "ah rauwkost", "ah rollade", "ah roombrie",
    "ah roze koek", "ah rozijnen", "ah rucola", "ah sambal",
    "ah satesaus", "ah schnitzel", "ah sinas", "ah siroop",
    "ah slasaus", "ah smeerkaas", "ah soepgroen", "ah speklap",
    "ah spitskool", "ah spruitjes", "ah suiker", "ah taart",
    "ah tauge", "ah tostiham", "ah uienring", "ah venkel",
    "ah vers sap", "ah visburger", "ah vissticks", "ah witlof",
    "ah witlofham", "ah worstjes", "ah zalm", "ah zalmblok",
    "ananas", "ansjovis", "antipasto", "appelmoes",
    "appelmoes cups", "appelstroop", "atjar", "augurken",
    "bakgember", "bakkersbol", "bakmeel", "bananenbrood",
    "basilicum", "basterdsuiker", "beenham", "biefstuk",
    "biefstukpuntjes", "bieslook", "bimi", "bio aardappelen",
    "bio agavesiroop", "bio bieten", "bio bleekselderij", "bio bloemkool",
    "bio jam", "bio paprika", "bio selderij", "bio sjalot",
    "bladerdeeg", "blauwe bes", "bleekselderij", "bleekseldery",
    "bleu d auve", "blik tonijn", "bloemenhoning", "bloemenhoning vloeibaar",
    "bloemkool", "bloemkoolrijst", "boerenleverworst", "bospaddenstoelensoep",
    "braadworst", "braadworst 4 stuks", "bramen", "broccoliroosjes",
    "bruin bollen", "buffelmozzarella", "burrata", "caesar dressing",
    "camembert", "cantaloupe", "carpaccio", "cherrytomaat",
    "cherrytomaten", "chinese cabbage", "chinese kool", "choc cookies",
    "chocoladereep", "citr sap", "citroensap", "cocktail sal",
    "cordon bleu", "cottage cheese", "cranberries", "cremepate",
    "crispy sla", "croissant", "croissants", "croutons",
    "dille", "dressing", "drink yoghurt", "drink yoghurt naturel",
    "drop", "eierkoeken", "farfalle", "feta",
    "filet americ", "filet american", "filodeeg", "flatbread",
    "frambozen", "frankfurter", "frikandel", "frikandel br",
    "frikandellen", "fritessaus", "fruitbiscuits", "garnalen",
    "garnalensalade", "gehaktmix", "geitenkaas", "geschoonde spruitjes",
    "gez pist mix", "gezouten pindas", "gorgonzola", "gorgonzola dop",
    "goulashsoep", "gr asperges", "grana padano", "grana padano dop",
    "granny smith", "griesmeel", "gril paprika", "grillworst",
    "grissini", "groene olijven", "groene peper", "groentebouillon",
    "groentemix", "groentesaus", "grof zeezout", "hacheekruid",
    "hacheevlees", "halvarine", "hamburger", "haricots",
    "honing", "ijsblokjes", "ijshoorntjes", "ijsje",
    "ijsjes", "jalapeno", "japanse rijstcrackermix", "jonagold",
    "kaasblok 48", "kaasblokjes", "kaaskoekjes", "kaasstengels",
    "kabeljauw", "kaiser wit", "kaiserbrood", "kalfskroket",
    "kaneel", "kaneel gem", "katenspek", "ketchup tube",
    "kipbraadworst", "kipdijfiletreepjes", "kipdijreep", "kipfilethaas",
    "kipfiletreep", "kipgehakt", "kipgrillwrst", "kippenbouillonblokjes",
    "kippendij", "kippensoep", "kiproerbak", "kipspiesjes",
    "knackebrod", "knoflooksaus", "koffiecups", "koffiemelk",
    "kokos", "kokoskoek", "kokosmakroon", "kokosmelk",
    "komijnzaad", "kriel", "krieltjes", "krok schnitz",
    "kruidenkaas", "kruidenmix", "kruidnoten", "kruimelvlaai",
    "lange vinger", "lekkerbekjes", "leverworst", "limoen",
    "limoenen", "macadamia", "maggi aroma", "maggi jus",
    "maggi jus na", "maggi saus", "mais", "maiskolven",
    "maiskorrels", "maizena", "mandarijn", "mango",
    "mango stukjes", "margarine", "margarine bladerdeeg", "mariebiscuit",
    "marshmallows", "mascarpone", "melkbiscuit", "meringue",
    "mexicaanse kruiden", "mexicaanse kruidenm", "mini krieltjes", "mini tompouc",
    "mosterdzaad", "mozzarella", "mozzarella classic", "mozzarella original",
    "mueslireep", "nectarines", "ned trostom", "nederlandse aardbeien",
    "notenmelange xxl", "olijf plak", "olijven basi", "olijven zonder pit",
    "ontbijtcrack", "ontbijtkoek", "ontbijtspek", "oregano",
    "oven frikandellen", "oven kroketten", "ovengroente", "paksoi",
    "paneermeel", "pangasius", "papika groen", "paprika",
    "paprika kruiden", "paprika rood", "pastrami", "pecannoten",
    "peen julienne", "pepertjes", "peterselie bos", "piccalilly",
    "pinda s gezouten", "pinda s ongezouten", "pink lady", "pistolet wit",
    "pizzadeeg", "popcorn zoet", "popcorn zout", "prosciutto crudo",
    "puntpaprika", "ragout", "rauwkost", "ravioli",
    "riblappen", "ricotta", "rijstcrackers", "risottorijst",
    "rode bieten gekookt", "rode kool", "roerbak italiaanse groenten", "rollade",
    "romaine sla", "rood kool", "rookvlees", "roomboter",
    "roomboter ongezout", "roombpuntjes", "roombrie", "roomijs",
    "roomkaas", "roosvicee", "roquefort", "roze glazuur",
    "rozijn bol", "rozijnen", "rucola", "rucolasla",
    "rucolasla melange", "runderchipolata", "runderreepje", "runderriblappen",
    "rundersaucijzen", "rundervink", "salami", "salami met pistache",
    "salmiak", "sambal", "sardines", "sate ajam",
    "satesaus", "scharrel kip cordon bleu", "schenkstroop", "schwarzwalderschinken",
    "seroendeng", "serranoham", "sinaas", "sinaasappel",
    "sinaasappelsap", "siroop", "slagersleverworst", "slamelange",
    "slamix", "slasaus", "smeerkaas", "smeltkaas",
    "snackradijs", "snoep", "snoepgroente", "snoepgroente tomatenmix",
    "soepballen", "soepgroen", "soepgroenten", "soepstengels",
    "speculaas", "spekblokjes", "speklap", "speklapjes",
    "sperziebonen", "spitskool", "spruiten", "spruitjes",
    "stokbrood", "stokbrood w", "straciatella", "sugar snaps",
    "suiker", "taart", "taco saus", "tafelzout",
    "tagliatelle roomsaus", "tauge", "tijger bruin", "tijger volk",
    "tijger wit", "tijgerbol", "tomaatblokje", "tomatenpassata",
    "tomatensoep", "tomato frito", "tompoucen", "tortillas",
    "tostibrood", "trostomaat", "tuinkers", "uienringen",
    "unox saus", "vanillevla", "varkenshaas", "varkenslever",
    "venkel", "verse pangasiusfilet", "vetsin", "visburger",
    "viskruiden", "vissticks", "vleestomaten", "vloeib boter",
    "vloeibare boter", "vrieslollies", "watermeloen", "witlofham",
    "witte basterdsuiker", "wok chinese groente", "wokgarnalen", "wokgemak garnalen",
    "wokgroente", "woknoedels", "worstjes", "worteltjes",
    "zaans bruin", "zaanse most", "zachte speculaas", "zalm",
    "zalmrolletje", "zeevruchten", "zeewier", "zilveruitjes",
    "zoete romatomaatjes", "zonnebl olie", "zonnebloemolie", "zout",
    "zuivelspread", "zuivelspread naturel", "zwarte olijven",
})
_CONSUMABLE_SEED_CATEGORIES = frozenset({
    "zuivel", "broodbeleg", "fruit", "bakkerij", "groente", "peulvrucht",
    "eieren", "graan", "saus", "soep", "maaltijd", "kruiden",
    "vleeswaren", "vlees", "drank", "pasta", "snack", "ontbijt", "babyvoeding",
    "olie",
})


def infer_food_consumable_from_seed(value: str | None) -> bool | None:
    """Return True for an independently recognized food term, else unknown.

    Never turn an unfamiliar name into an explicit non-consumable decision.
    Matching tokens rather than substrings protects names like 'eiersnijder'.
    """
    normalized = normalize_taxonomy_text(value)
    if not normalized:
        return None
    if normalized in _CONSUMABLE_EXACT_LEGACY_NAMES:
        return True
    hits = set()
    for item in _seed_payload().get("taxonomy") or []:
        terms = [item.get("canonical_name"), *(item.get("synonyms") or [])]
        if any(contains_taxonomy_term(normalized, normalize_taxonomy_text(term))
               for term in terms if normalize_taxonomy_text(term)):
            hits.add(normalize_taxonomy_text(item.get("category")))
    if hits and hits.issubset(_CONSUMABLE_SEED_CATEGORIES):
        return True
    return None


# PR745 12B (extended): exact, independently recognizable non-food items.
# Ambiguous brands, partial generic labels and unidentified items stay unknown.
# These sets are attributes only; never use them to match product identities.
_NONFOOD_CONSUMABLE_EXACT_NAMES = frozenset({
    "afwasmiddel", "ah afwas", "ah bleek", "ah paracetam",
    "ah servetten", "ah toiletpapier 3 laags 8 12 rollen", "ah vaatwas", "ah wasmiddel",
    "ah wasverz", "ah zakdoekje", "allesreiniger", "aluminiumfolie",
    "babydoekjes", "bakpapier", "bleekmiddel", "boterhamzak",
    "boterhamzakjes", "cadeaupapier", "conditioner", "deodorant",
    "douchegel", "glor wc blok", "glorix wc bl", "guhl cond",
    "guhl shamp", "handzeep", "houtskool", "keukenpapier",
    "keukenrol", "keukenrollen", "luiers", "maandverband",
    "neusspray", "papieren zakdoekjes", "paracetamol", "robijn wvz",
    "sanex roller", "schoonmaakazijn", "schoonmazijn", "sens tandp",
    "servet happy", "servetten", "shampoo", "tampons",
    "tandpasta", "toiletblok", "toiletpapier", "trekbandzak",
    "trekbandzakken", "vaatwasmiddel", "vaatwastabletten", "vaatwaszout",
    "vershoudfolie", "vochtig toiletpapier", "vochtig tp", "vuilniszak",
    "vuilniszakken", "wasmiddel", "wasverzachter", "waterwipes babydoekjes",
    "wc eend", "wc papier", "wc reiniger", "wenskaart",
    "wvz abrikoos 0 75l", "wvz orichide", "wvz zeebries", "zeep",
    "zwit doekjes", "zwitsal doekjes",
})
_DURABLE_EXACT_NAMES = frozenset({
    "ah jute tas", "ah kerstdorp", "air up fles", "airfryer",
    "badlaken", "beddengoed", "bestekset", "bewaarblik",
    "bewaardoos", "bewaardozen", "bier glas", "bierglas",
    "bio jute tas", "blender", "boek", "boeken",
    "boodschappentas", "braadpan", "broodrooster", "cutterset",
    "dekbed", "deurmat", "disney krans", "drinkglas",
    "eiersnijder", "flesopener", "frituurpan", "hamer",
    "handdoek", "handscanner", "jute tas", "kaasschaaf",
    "kerstdorp", "keukenmachine", "koekenpan", "koeltas",
    "koffiemachine", "koffiemok", "kookpan", "kop en schotel",
    "kurkentrekker", "kussen", "kwastenset", "lepel",
    "maatbeker", "meetlint", "melkopschuimer", "micro cable",
    "mok", "opbergdoos", "schaar", "schroevendraaier",
    "serviesset", "sneeuwpop decoratie", "snijplank", "soundbox",
    "staafmixer", "steelpan", "stofzuiger", "stopcontact",
    "strijkijzer", "tafelmes", "theedoek", "theelepel",
    "usb kabel", "vergiet", "verlengsnoer", "vliegtuigje speelgoed",
    "vork", "waterglas", "waterkoker", "wijnglas",
    "wijnglazen", "zoutstrooier",
})


def infer_consumable_classification(value: str | None) -> bool | None:
    """One tri-state classification authority; None means insufficient evidence."""
    normalized = normalize_taxonomy_text(value)
    if not normalized:
        return None
    positive = normalized in _NONFOOD_CONSUMABLE_EXACT_NAMES
    negative = normalized in _DURABLE_EXACT_NAMES
    if positive and negative:
        return None
    if negative:
        return False
    if positive:
        return True
    return infer_food_consumable_from_seed(value)


def _fallback_rules_from_seed(retailer_code: str | None = None) -> list[dict[str, Any]]:
    payload = _seed_payload()
    rules: list[dict[str, Any]] = []
    for item in payload.get("taxonomy") or []:
        intent_key = str(item.get("intent_key") or "").strip()
        terms = [item.get("canonical_name"), *(item.get("synonyms") or [])]
        for priority_offset, term in enumerate(terms):
            normalized = normalize_taxonomy_text(term)
            if normalized and intent_key:
                rules.append({
                    "intent_key": intent_key,
                    "normalized_term": normalized,
                    "priority": max(1, 1000 - priority_offset),
                    "source": "seed_file",
                })
    for item in payload.get("retailer_receipt_terms") or []:
        item_retailer = normalize_taxonomy_text(item.get("retailer_code"))
        if retailer_code and item_retailer != normalize_taxonomy_text(retailer_code):
            continue
        normalized = normalize_taxonomy_text(item.get("receipt_term"))
        intent_key = str(item.get("intent_key") or "").strip()
        if normalized and intent_key:
            rules.append({
                "intent_key": intent_key,
                "normalized_term": normalized,
                "priority": 1200,
                "source": "retailer_seed_file",
            })
    return _sort_taxonomy_rules(rules)


def _sort_taxonomy_rules(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        rules,
        key=lambda row: (
            -int(row.get("priority") or 0),
            -len(str(row.get("normalized_term") or "").split()),
            -len(str(row.get("normalized_term") or "")),
            str(row.get("normalized_term") or ""),
        ),
    )


@lru_cache(maxsize=32)
def load_taxonomy_rules(retailer_code: str | None = None) -> tuple[dict[str, Any], ...]:
    normalized_retailer = normalize_taxonomy_text(retailer_code)
    try:
        ensure_product_taxonomy_seeded()
        with _database_engine().begin() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT intent_key, normalized_synonym AS normalized_term, priority, source
                    FROM product_taxonomy_synonyms
                    WHERE COALESCE(is_active, 1) = 1

                    UNION ALL

                    SELECT intent_key, normalized_receipt_term AS normalized_term, 1200 AS priority, source
                    FROM retailer_receipt_terms
                    WHERE COALESCE(is_active, 1) = 1
                      AND (:retailer_code = '' OR retailer_code = :retailer_code)
                    """
                ),
                {"retailer_code": normalized_retailer},
            ).mappings().all()
        return tuple(_sort_taxonomy_rules([dict(row) for row in rows]))
    except Exception:
        return tuple(_fallback_rules_from_seed(normalized_retailer or None))


def classify_product_intent_from_taxonomy(text_value: str | None, retailer_code: str | None = None) -> str:
    normalized = normalize_taxonomy_text(text_value)
    if not normalized:
        return ""

    for rule in load_taxonomy_rules(retailer_code):
        normalized_term = str(rule.get("normalized_term") or "")
        if contains_taxonomy_term(normalized, normalized_term):
            return str(rule.get("intent_key") or "")

    return ""


def _fallback_metadata_from_seed() -> dict[str, dict[str, str]]:
    metadata: dict[str, dict[str, str]] = {}
    for item in _seed_payload().get("taxonomy") or []:
        intent_key = str(item.get("intent_key") or "").strip()
        if not intent_key:
            continue
        metadata[intent_key] = {
            "intent_key": intent_key,
            "canonical_name": str(item.get("canonical_name") or intent_key).strip(),
            "category": normalize_taxonomy_text(item.get("category")),
            "product_type": normalize_taxonomy_text(item.get("product_type")),
        }
    return metadata


@lru_cache(maxsize=1)
def load_taxonomy_metadata() -> dict[str, dict[str, str]]:
    try:
        ensure_product_taxonomy_seeded()
        with _database_engine().begin() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT intent_key, canonical_name, category, product_type
                    FROM product_taxonomy
                    WHERE COALESCE(is_active, 1) = 1
                    """
                )
            ).mappings().all()
        return {
            str(row["intent_key"]): {
                "intent_key": str(row["intent_key"]),
                "canonical_name": str(row["canonical_name"] or row["intent_key"]),
                "category": normalize_taxonomy_text(row["category"]),
                "product_type": normalize_taxonomy_text(row["product_type"]),
            }
            for row in rows
            if row.get("intent_key")
        }
    except Exception:
        return _fallback_metadata_from_seed()


def get_taxonomy_metadata_for_intent(intent_key: str | None) -> dict[str, str]:
    key = str(intent_key or "").strip()
    if not key:
        return {"intent_key": "", "canonical_name": "", "category": "", "product_type": ""}
    return load_taxonomy_metadata().get(
        key,
        {"intent_key": key, "canonical_name": key, "category": "", "product_type": ""},
    )


_ALLOWED_GPC_CANDIDATE_STRATEGIES = {
    "taxonomy_rank",
    "semantic_terms",
    "manual_only",
}


def audit_gpc_candidate_coverage_policy() -> dict[str, Any]:
    """Validate that every seeded product intent declares its GPC candidate path.

    New taxonomy intents may use the generic taxonomy ranker, explicit semantic
    bridge terms, or an intentional manual-only policy with a reason. This keeps
    missing candidate logic from surfacing only in the UI.
    """

    violations: list[str] = []
    counts = {
        "taxonomy_rank": 0,
        "semantic_terms": 0,
        "manual_only": 0,
    }
    taxonomy_rows = list(_seed_payload().get("taxonomy") or [])

    for item in taxonomy_rows:
        intent_key = str(item.get("intent_key") or "").strip()
        strategy = str(item.get("gpc_candidate_strategy") or "").strip()
        terms = [
            " ".join(str(value or "").strip().split())
            for value in (item.get("gpc_candidate_terms") or [])
            if " ".join(str(value or "").strip().split())
        ]
        exempt_reason = str(item.get("gpc_auto_suggestion_exempt_reason") or "").strip()

        if not intent_key:
            violations.append("taxonomy row without intent_key")
            continue
        if strategy not in _ALLOWED_GPC_CANDIDATE_STRATEGIES:
            violations.append(
                f"{intent_key}: missing/unknown gpc_candidate_strategy={strategy!r}"
            )
            continue

        counts[strategy] += 1
        if strategy == "semantic_terms" and not terms:
            violations.append(
                f"{intent_key}: semantic_terms strategy requires gpc_candidate_terms"
            )
        if strategy == "manual_only" and not exempt_reason:
            violations.append(
                f"{intent_key}: manual_only strategy requires gpc_auto_suggestion_exempt_reason"
            )

    return {
        "ok": not violations,
        "taxonomy_count": len(taxonomy_rows),
        "counts": counts,
        "violations": violations,
    }


def load_gpc_candidate_strategy(intent_key: str | None = None) -> str:
    requested_intent = str(intent_key or "").strip()
    if not requested_intent:
        return ""

    for item in _seed_payload().get("taxonomy") or []:
        if str(item.get("intent_key") or "").strip() != requested_intent:
            continue
        return str(item.get("gpc_candidate_strategy") or "").strip()

    return ""


@lru_cache(maxsize=128)
def load_gpc_candidate_terms(intent_key: str | None = None) -> tuple[str, ...]:
    """Return semantic GPC search terms without adding classifier synonyms.

    These terms bridge a Dutch product intent to the wording used by the
    bundled official GPC reference. They are candidate hints only: they do not
    make the taxonomy classifier claim a meat species or a final Brick.
    """

    requested_intent = str(intent_key or "").strip()
    if not requested_intent:
        return ()

    for item in _seed_payload().get("taxonomy") or []:
        if str(item.get("intent_key") or "").strip() != requested_intent:
            continue

        terms: list[str] = []
        seen: set[str] = set()
        for value in item.get("gpc_candidate_terms") or []:
            term = " ".join(str(value or "").strip().split())
            normalized = normalize_taxonomy_text(term)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            terms.append(term)
        return tuple(terms)

    return ()


def _variant_rules_from_seed(intent_key: str | None = None) -> list[dict[str, Any]]:
    requested_intent = str(intent_key or "").strip()
    rules: list[dict[str, Any]] = []
    for item in _seed_payload().get("product_variant_terms") or []:
        item_intent = str(item.get("intent_key") or "").strip()
        if requested_intent and item_intent != requested_intent:
            continue
        variant_term = str(item.get("variant_term") or "").strip()
        normalized_variant = normalize_taxonomy_text(variant_term)
        if not item_intent or not normalized_variant:
            continue
        search_terms = [
            normalize_taxonomy_text(search_term)
            for search_term in (item.get("search_terms") or [])
            if normalize_taxonomy_text(search_term)
        ]
        gpc_candidate_terms = [
            " ".join(str(candidate_term or "").strip().split())
            for candidate_term in (item.get("gpc_candidate_terms") or [])
            if " ".join(str(candidate_term or "").strip().split())
        ]
        rules.append({
            "intent_key": item_intent,
            "variant_term": variant_term,
            "normalized_variant_term": normalized_variant,
            "variant_type": normalize_taxonomy_text(item.get("variant_type")),
            "search_terms": search_terms,
            "gpc_candidate_terms": gpc_candidate_terms,
            "confidence": float(item.get("confidence") or 1.0),
            "source": str(item.get("source") or "taxonomy_seed"),
        })
    return sorted(
        rules,
        key=lambda row: (
            -len(str(row.get("normalized_variant_term") or "").split()),
            -len(str(row.get("normalized_variant_term") or "")),
            str(row.get("normalized_variant_term") or ""),
        ),
    )


@lru_cache(maxsize=64)
def load_product_variant_terms(intent_key: str | None = None) -> tuple[dict[str, Any], ...]:
    return tuple(_variant_rules_from_seed(intent_key))
