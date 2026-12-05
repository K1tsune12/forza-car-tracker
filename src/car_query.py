"""
Search and filtering shared by the desktop window and the web page.

Search syntax (case and accent insensitive, every term must match):
  ferrari 2024          plain words: match any field or tag
  "track toys"          quoted phrase
  -suv                  a leading minus excludes
  make:ferrari,porsche  field filters; commas mean "any of"
  type: class: country: collection: addon: tag: name: year: added: pi: is:
  class:S1   class:A-S1   class:600-700   pi:>800
  year:2020-2024   year:>2000   year:1990s
  added:new   added:8   added:launch   added:7-9
  is:owned   is:missing   is:new   is:tagged   is:untagged   is:carpass
Portuguese and Spanish field names and values work too (marca:, classe:/clase:,
pais:, ano:, serie:novo/nuevo, status:tenho/falta, estado:tengo/falta).
"""

import re

from tracker_data import CLASS_RANK, norm_text

FIELD_ALIASES = {
    "make": "make", "brand": "make",
    "name": "name", "car": "name", "model": "name",
    "type": "type", "division": "type", "div": "type",
    "class": "class", "cls": "class",
    "pi": "pi",
    "country": "country", "from": "country",
    "collection": "collection", "coll": "collection", "source": "collection",
    "addon": "addon", "addons": "addon", "dlc": "addon",
    "tag": "tag", "tags": "tag",
    "year": "year", "yr": "year",
    "added": "added", "season": "added", "series": "added",
    "is": "is", "show": "is",
    # Portuguese / Spanish field names (accents optional)
    "marca": "make", "nome": "name", "nombre": "name", "carro": "name", "coche": "name",
    "tipo": "type", "classe": "class", "clase": "class", "pais": "country",
    "colecao": "collection", "coleccion": "collection", "extra": "addon",
    "extras": "addon", "etiqueta": "tag", "etiquetas": "tag", "ano": "year",
    "anio": "year", "adicionado": "added", "anadido": "added", "temporada": "added",
    "serie": "added", "status": "is", "estado": "is",
}

# a token is [-][field:]value[,value...] where a value is "quoted" or bare
_VAL = r'(?:"[^"]*"?|[^\s,"]+)'
TOKEN_RE = re.compile(r'(-?)(?:([^\W\d_]+):)?(' + _VAL + r'(?:,' + _VAL + r')*,?)')
VALUE_RE = re.compile(r'"([^"]*)"?|([^,"]+)')


class Clause:
    """One search term: an optional field, its accepted values, and negation."""

    def __init__(self, neg, field, values):
        self.neg = neg
        self.field = field
        self.values = values

    def __repr__(self):
        return f"Clause(neg={self.neg}, field={self.field}, values={self.values})"


def parse_query(text):
    """Split the search box text into Clauses (unknown 'x:y' stays plain text)."""
    clauses = []
    for m in TOKEN_RE.finditer(text or ""):
        neg, field, raw = m.group(1) == "-", m.group(2), m.group(3)
        parts = [(a if a or b == "" else b).strip()
                 for a, b in VALUE_RE.findall(raw)]
        parts = [p for p in parts if p]
        if field:
            key = FIELD_ALIASES.get(norm_text(field))
            if key is not None:
                if parts:
                    clauses.append(Clause(neg, key, parts))
                continue
            parts = [f"{field}:{' '.join(parts)}"]
        value = " ".join(parts).strip()
        if value.endswith(":") and FIELD_ALIASES.get(norm_text(value[:-1])):
            continue   # a field typed without its value yet: ignore, don't hide all
        if value and value != "-":
            clauses.append(Clause(neg, None, [value]))
    return clauses


def _num_spec(spec):
    """'700' / '600-700' / '>800' / '<=500' -> (low, high) inclusive, or None."""
    spec = spec.strip().replace(" ", "")
    m = re.fullmatch(r"(>=|<=|>|<)(\d+)", spec)
    if m:
        op, n = m.group(1), int(m.group(2))
        return {">": (n + 1, None), ">=": (n, None),
                "<": (None, n - 1), "<=": (None, n)}[op]
    m = re.fullmatch(r"(\d+)-(\d+)", spec)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return (min(a, b), max(a, b))
    if spec.isdigit():
        return (int(spec), int(spec))
    return None


def _in_range(value, rng):
    if value is None or rng is None:
        return False
    lo, hi = rng
    return (lo is None or value >= lo) and (hi is None or value <= hi)


def _year_match(car, spec):
    m = re.fullmatch(r"(\d{3})0s", spec.strip().lower())
    if m:
        start = int(m.group(1)) * 10
        return _in_range(car.get("_year"), (start, start + 9))
    return _in_range(car.get("_year"), _num_spec(spec))


def _class_match(car, spec):
    s = spec.strip().upper()
    if s in CLASS_RANK:
        return car.get("_class") == s
    m = re.fullmatch(r"([A-Z]\d?)-([A-Z]\d?)", s)
    if m and m.group(1) in CLASS_RANK and m.group(2) in CLASS_RANK:
        lo, hi = sorted((CLASS_RANK[m.group(1)], CLASS_RANK[m.group(2)]))
        rank = CLASS_RANK.get(car.get("_class"), -1)
        return lo <= rank <= hi
    return _in_range(car.get("_pi"), _num_spec(s))


def _season_number(name):
    m = re.search(r"(\d+)", name or "")
    return int(m.group(1)) if m else None


def _added_match(car, spec, gd):
    s = norm_text(spec).replace(" ", "")
    added = car.get("Added", "")
    if not gd.seasons:
        return False
    if s in ("new", "newest", "latest", "last", "__latest__", "novo", "novos", "nova",
             "nuevo", "nuevos", "nueva", "ultima", "ultimo"):
        return gd.is_new(car)
    if s in ("post", "__post__", "any", "series"):
        return car.get("_added_rank", -1) > 0
    if s in ("launch", "base", "original", "0", "lancamento", "lanzamiento"):
        return car.get("_added_rank", -1) == 0
    m = re.fullmatch(r"(?:s|series)?(\d+)(?:-(?:s|series)?(\d+))?", s)
    if m:
        num = _season_number(added) if car.get("_added_rank", -1) > 0 else None
        if num is None:
            return False
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        return min(a, b) <= num <= max(a, b)
    season = gd.season_by_name.get(added, {})
    return s in norm_text(added + season.get("title", "")).replace(" ", "")


def _is_match(car, spec, gd):
    s = norm_text(spec)
    cid = car["_id"]
    if s in ("owned", "have", "got", "done", "tenho", "meu", "meus", "possuo",
             "tengo", "mio", "mios"):
        return cid in gd.owned
    if s in ("missing", "notowned", "need", "todo", "unowned", "falta", "faltando",
             "faltam", "faltan", "faltante", "faltantes"):
        return cid not in gd.owned
    if s in ("new", "latest", "novo", "novos", "nuevo", "nuevos"):
        return gd.is_new(car)
    if s in ("tagged", "comtag", "etiquetado"):
        return bool(gd.tags.get(cid))
    if s in ("untagged", "semtag", "sinetiqueta"):
        return not gd.tags.get(cid)
    if s in ("carpass", "pass", "dlc"):
        return bool(car.get("Add-Ons"))
    return False


def _value_match(car, field, value, gd):
    v = norm_text(value)
    if field == "make":
        return v in norm_text(car.get("Make", ""))
    if field == "name":
        return v in norm_text(car.get("Car Name", ""))
    if field == "type":
        return v in norm_text(car.get("Car Type", ""))
    if field == "country":
        return v in norm_text(car.get("Country", ""))
    if field == "collection":
        return any(v in norm_text(t) for t in car.get("Collection", "").split(","))
    if field == "addon":
        if v in ("none", "no", "-", "nenhum", "ninguno"):
            return not car.get("Add-Ons")
        return v in norm_text(car.get("Add-Ons", ""))
    if field == "tag":
        tags = gd.tags.get(car["_id"], ())
        if v in ("any", "*", "qualquer", "cualquiera"):
            return bool(tags)
        if v in ("none", "nenhuma", "ninguna"):
            return not tags
        return any(v in norm_text(t) for t in tags)
    if field == "year":
        return _year_match(car, value)
    if field == "class":
        return _class_match(car, value)
    if field == "pi":
        return _in_range(car.get("_pi"), _num_spec(value))
    if field == "added":
        return _added_match(car, value, gd)
    if field == "is":
        return _is_match(car, value, gd)
    # plain text: any field or tag
    hay = car.get("_search", "")
    tags = gd.tags.get(car["_id"])
    if tags:
        hay = hay + " " + norm_text(" ".join(tags))
    return v in hay


def clause_match(car, clause, gd):
    """True if a car satisfies one Clause (any of its values; negation applied)."""
    hit = any(_value_match(car, clause.field, val, gd) for val in clause.values)
    return not hit if clause.neg else hit


def adv_match(car, adv, gd):
    """True if a car passes the structured dropdown filters in `adv`.

    adv keys (missing or 'All' = no filter): Make, Collection, Country,
    Car Type, Add-Ons, tag, class_from, class_to, year_from, year_to, added.
    """
    for field in ("Make", "Country", "Car Type", "Add-Ons"):
        sel = adv.get(field)
        if sel and sel != "All" and car.get(field, "") != sel:
            return False
    sel = adv.get("Collection")
    if sel and sel != "All":
        if sel not in [t.strip() for t in car.get("Collection", "").split(",")]:
            return False

    rank = CLASS_RANK.get(car.get("_class"), -1)
    cf, ct = adv.get("class_from"), adv.get("class_to")
    if cf and cf != "All" and rank < CLASS_RANK.get(cf, -1):
        return False
    if ct and ct != "All" and rank > CLASS_RANK.get(ct, 99):
        return False

    year = car.get("_year")
    yf, yt = adv.get("year_from"), adv.get("year_to")
    if yf and yf != "All" and (year is None or year < int(yf)):
        return False
    if yt and yt != "All" and (year is None or year > int(yt)):
        return False

    added = adv.get("added")
    if added and added != "All":
        if added == "__latest__":
            if not gd.is_new(car):
                return False
        elif added == "__post__":
            if car.get("_added_rank", -1) <= 0:
                return False
        elif car.get("Added") != added:
            return False

    tsel = adv.get("tag")
    if tsel and tsel != "All":
        tags = gd.tags.get(car["_id"], set())
        if tsel == "__any__":
            return bool(tags)
        if tsel == "__none__":
            return not tags
        return tsel in tags
    return True


def filter_cars(gd, query="", show="All", adv=None):
    """Cars of a GameData that pass the search text, Show filter and dropdowns."""
    clauses = parse_query(query)
    adv = adv or {}
    out = []
    for c in gd.cars:
        owned = c["_id"] in gd.owned
        if show == "Owned" and not owned:
            continue
        if show == "Not owned" and owned:
            continue
        if not adv_match(c, adv, gd):
            continue
        if all(clause_match(c, cl, gd) for cl in clauses):
            out.append(c)
    return out


def sort_cars(cars, col, reverse, gd):
    """Sort in place by a column id ('owned', 'tags', 'added' or a data header).
    Car Class sorts by PI and Added by season order; ties fall back to name."""
    def name_key(c):
        return (c.get("_year") or 0, norm_text(c.get("Car Name", "")))

    if not col:
        return cars
    if col == "owned":
        cars.sort(key=lambda c: (c["_id"] in gd.owned, name_key(c)), reverse=reverse)
    elif col == "tags":
        cars.sort(key=lambda c: (", ".join(sorted(gd.tags.get(c["_id"], ()))).lower(),
                                 name_key(c)), reverse=reverse)
    elif col in ("added", "Added"):
        cars.sort(key=lambda c: (c.get("_added_rank", -1), name_key(c)), reverse=reverse)
    elif col == "Car Class":
        cars.sort(key=lambda c: (c.get("_pi") or 0, name_key(c)), reverse=reverse)
    elif col == "Car Name":
        cars.sort(key=name_key, reverse=reverse)
    else:
        cars.sort(key=lambda c: (norm_text(c.get(col, "")), name_key(c)), reverse=reverse)
    return cars
