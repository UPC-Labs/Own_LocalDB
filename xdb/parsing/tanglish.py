"""Tanglish (Tamil written in English letters) keywords.

Every Tanglish word is just another spelling of an English keyword, so the
engines never know the difference:

    kaattu * ingirunthu students enga id = 1
    ==  SELECT * FROM students WHERE id = 1

To add or change a word, edit ALIASES below. Spelling in Tanglish varies from
person to person, so list every spelling you want to accept. Matching is
case-insensitive. Only keyword positions are translated: a table, column or
value that happens to be spelled like an alias is left alone.
"""

# English keyword -> accepted Tanglish spellings
ALIASES = {
    # commands
    "create": ("uruvaaku", "uruvakku", "urvaakku"),
    "show": ("kaami", "kaamii"),
    "use": ("edu", "payanpaduthu", "payan"),
    "remove": ("neekku", "neeku", "neeki"),
    "make": ("sei", "seiyyu", "seyyu"),
    "include": ("serthu", "serthidu", "serkku", "sertthu"),
    "select": ("kaattu", "kaatu", "kaadu"),
    "update": ("maathru", "matru", "maatru", "maathi"),
    "exclude": ("azhi", "alli", "azhithidu"),
    "delete": ("thudai", "thudaichidu"),
    "count": ("ennu", "ennikkai", "ennikai"),
    "export": ("etrumathi", "yetrumathi", "yetrumadhi"),
    "import": ("irakkumathi", "irakumathi", "irakkumadhi"),
    "exit": ("veliye", "veliyeru", "veliyera"),
    # words inside commands
    "from": ("ingirunthu", "irunthu", "ilirunthu"),
    "where": ("enga", "yenga"),
    "set": ("amai", "vai"),
    "group": ("kuzhu", "kulu"),
    "order": ("varisai", "varisaipadi"),
    "by": ("padi", "mulam"),
    "asc": ("yeruvu", "erumbadi"),
    "desc": ("irangu", "irangumbadi"),
    "all": ("ellam", "ellaam"),
    "into": ("ulle", "ullae"),
    "as": ("aaga", "aga"),
    "in": ("il", "la"),
    "and": ("matrum", "mattrum"),
    "like": ("pola", "pondra"),
    "limit": ("varambu",),
    "offset": ("thavirthu", "thavir"),
    "distinct": ("thanithu", "thani"),
    "between": ("idaiyil", "idaiye"),
    "not": ("alla", "illai"),
    "join": ("inai", "inaippu"),
    "on": ("adippadaiyil",),
    "having": ("kondirukkum",),
    "sum": ("kootal", "kootu"),
    "avg": ("sarasari",),
    "min": ("kuraivu", "kuraintha"),
    "max": ("athigam", "athikam"),
    "values": ("mathippugal", "mathippu"),
    "begin": ("thodangu",),
    "commit": ("uruthisei", "uruthi"),
    "rollback": ("thirumbu", "thirumbipo"),
    "describe": ("vivaram",),
    "explain": ("vilakku",),
    "or": ("allathu", "illaena"),
    # plural forms Tamil speakers naturally write (databasegal, tablegal)
    "databases": ("databasegal", "databasekal"),
    "tables": ("tablegal", "tablekal"),
}

_LOOKUP = {}
for _english, _spellings in ALIASES.items():
    for _word in _spellings:
        _LOOKUP[_word.lower()] = _english


def canonical(word):
    """Return the English keyword for a word (Tanglish or English), lowercase."""
    low = word.lower()
    return _LOOKUP.get(low, low)
