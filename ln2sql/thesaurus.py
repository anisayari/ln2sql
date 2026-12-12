import os
import unicodedata


class Thesaurus:
    def __init__(self):
        self.dictionary = {}

    def add_entry(self, word, synonyms):
        self.dictionary[word] = synonyms

    def add_synonym_to_a_word(self, word, synonym):
        self.dictionary[word].append(synonym)

    def add_synonyms_to_a_word(self, word, synonyms):
        if word in self.dictionary:
            self.dictionary[word] += synonyms
        else:
            self.dictionary[word] = synonyms

    def get_synonyms_of_a_word(self, word):
        return self.dictionary.get(word, [])

    def remove_accents(self, string):
        nkfd_form = unicodedata.normalize('NFKD', str(string))
        return "".join([c for c in nkfd_form if not unicodedata.combining(c)])

    @staticmethod
    def _generate_path(path):
        cwd = os.path.dirname(__file__)
        filename = os.path.join(cwd, path)
        return filename

    def load(self, path):
        # MyThes dictionaries declare their encoding and number of meanings.
        # Parentheses are optional and cannot be used to distinguish headers.
        with open(self._generate_path(path), "rb") as stream:
            encoding = stream.readline().decode("ascii").strip()
            for raw in stream:
                header = raw.decode(encoding).strip()
                if not header:
                    continue
                word, count = header.rsplit("|", 1)
                word = self.remove_accents(word)
                for _ in range(int(count)):
                    meaning = stream.readline()
                    if not meaning:
                        raise ValueError("Missing synonym row for " + word)
                    fields = meaning.decode(encoding).strip().split("|")[1:]
                    synonyms = [self.remove_accents(field.strip()) for field in fields if field.strip()]
                    self.add_synonyms_to_a_word(word, synonyms)

    def print_me(self):
        for keys, values in list(self.dictionary.items()):
            print(keys)
            print(values)
