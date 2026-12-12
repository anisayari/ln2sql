import re

from ln2sql.ln2sql import Ln2sql

DATABASE_PATH = 'database_store/'
LANG_PATH = 'lang_store/'
THESAURUS_PATH = 'thesaurus_store/'


def _clean_output(s):
    s = s.split("SELECT")[1]  # remove table schema
    s = re.sub("\\033.*?m", "", s)  # remove color codes
    s = s.replace('\n', ' ')  # remove '\n'
    s = s.split(';')[0]  # remove spaces after ;
    s = "SELECT" + s + ';'  # put back lost SELECT and ';'
    return s


def test_all_meanings_and_declared_encoding(tmpdir):
    from ln2sql.thesaurus import Thesaurus

    path = tmpdir.join("words.dat")
    path.write_binary("ISO8859-1\ncafé|2\n(n)|bar\n(n)|boisson|thé\n".encode("latin1"))
    thesaurus = Thesaurus()
    thesaurus.load(str(path))
    assert thesaurus.get_synonyms_of_a_word("cafe") == ["bar", "boisson", "the"]


def test_french_thesaurus():
    frenchThesaurusUsing = [
        {
            'input': "Compte le nombre d'étudiant",
            'database': DATABASE_PATH + 'ecole.sql',
            'language': LANG_PATH + 'french.csv',
            'thesaurus': THESAURUS_PATH + 'th_french.dat',
            'output': "SELECT COUNT(*) FROM eleve;"
        },
        {
            'input': "Compte le nombre des dénomination des étudiant",
            'database': DATABASE_PATH + 'ecole.sql',
            'language': LANG_PATH + 'french.csv',
            'thesaurus': THESAURUS_PATH + 'th_french.dat',
            'output': "SELECT COUNT(eleve.nom) FROM eleve;"
        },
        {
            'input': "Quelles sont les ancienneté et les dénomination des élève ?",
            'database': DATABASE_PATH + 'ecole.sql',
            'language': LANG_PATH + 'french.csv',
            'thesaurus': THESAURUS_PATH + 'th_french.dat',
            'output': "SELECT eleve.age, eleve.nom FROM eleve;"
        },
        {
            'input': "Quelles sont les ancienneté et les dénomination des étudiant ?",
            'database': DATABASE_PATH + 'ecole.sql',
            'language': LANG_PATH + 'french.csv',
            'thesaurus': THESAURUS_PATH + 'th_french.dat',
            'output': "SELECT eleve.age, eleve.nom FROM eleve;"
        },
        {
            'input': "Quelles sont les salle des classe",
            'database': DATABASE_PATH + 'ecole.sql',
            'language': LANG_PATH + 'french.csv',
            'thesaurus': THESAURUS_PATH + 'th_french.dat',
            'output': "SELECT classe.salle FROM classe;"
        },
        {
            'input': "Quelles sont les salle des cours",
            'database': DATABASE_PATH + 'ecole.sql',
            'language': LANG_PATH + 'french.csv',
            'thesaurus': THESAURUS_PATH + 'th_french.dat',
            'output': "SELECT classe.salle FROM classe;"
        },
        {
            'input': "Quelles sont les pièce des cours",
            'database': DATABASE_PATH + 'ecole.sql',
            'language': LANG_PATH + 'french.csv',
            'thesaurus': THESAURUS_PATH + 'th_french.dat',
            'output': "SELECT classe.salle FROM classe;"
        },
        {
            'input': "Compte les dénomination des étudiant dont les dénomination sont BELLE",
            'database': DATABASE_PATH + 'ecole.sql',
            'language': LANG_PATH + 'french.csv',
            'thesaurus': THESAURUS_PATH + 'th_french.dat',
            'output': "SELECT COUNT(eleve.nom) FROM eleve WHERE eleve.nom = 'belle';"
        },
        {
            'input': "Compte les dénomination des étudiant dont les dénomination sont BELLE et l'ancienneté est 25",
            'database': DATABASE_PATH + 'ecole.sql',
            'language': LANG_PATH + 'french.csv',
            'thesaurus': THESAURUS_PATH + 'th_french.dat',
            'output': "SELECT COUNT(eleve.nom) FROM eleve WHERE eleve.nom = 'belle' AND eleve.age = '25';"
        }
    ]
    first = frenchThesaurusUsing[0]
    parser = Ln2sql(first['database'], first['language'], thesaurus_path=first['thesaurus'])
    for test in frenchThesaurusUsing:
        assert _clean_output(parser.get_query(test['input'])) == test['output']


def notImplementedYet():
    notImplementedYet = [
        {
            'input': "Quel est le cours où la pièce est B45",
            'database': DATABASE_PATH + 'ecole.sql',
            'language': LANG_PATH + 'french.csv',
            'thesaurus': THESAURUS_PATH + 'th_french.dat',
            'output': "SELECT * FROM classe WHERE classe.salle = 'b45';"
        }
    ]
