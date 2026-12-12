#!/usr/bin/python3
import os

from .database import Database
from .langConfig import LangConfig
from .parser import Parser
from .parsingException import ParsingException
from .stopwordFilter import StopwordFilter
from .thesaurus import Thesaurus
from .constants import without_color
from .query import write_queries

class Ln2sql:
    def __init__(
            self,
            database_path,
            language_path,
            json_output_path=None,
            thesaurus_path=None,
            stopwords_path=None,
            color=False
    ):
        if color == False:
            without_color()

        database = Database()
        self.stopwordsFilter = None

        if thesaurus_path:
            thesaurus = Thesaurus()
            thesaurus.load(thesaurus_path)
            database.set_thesaurus(thesaurus)

        if stopwords_path:
            self.stopwordsFilter = StopwordFilter()
            self.stopwordsFilter.load(stopwords_path)

        database.load(database_path)
        # database.print_me()

        config = LangConfig()
        config.load(language_path)

        self.parser = Parser(database, config)
        self.json_output_path = json_output_path
        # Input paths are resolved relative to this package, while output
        # paths are relative to the caller's working directory.
        self._inputs = {
            os.path.normcase(os.path.realpath(os.path.join(os.path.dirname(__file__), path)))
            for path in (database_path, language_path, thesaurus_path, stopwords_path) if path
        }

    def get_query(self, input_sentence):
        queries = self.parser.parse_sentence(input_sentence, self.stopwordsFilter)

        if self.json_output_path:
            if os.path.normcase(os.path.realpath(self.json_output_path)) in self._inputs:
                raise ParsingException("JSON output must be separate from input files.")
            write_queries(queries, self.json_output_path)

        full_query = ''

        for query in queries:
            full_query += str(query)
            print(query)

        return full_query

    def remove_json(self, filename="output.json"):
        if os.path.exists(filename):
            os.remove(filename)
