import re
import unicodedata
import functools
from threading import Thread

from .parsingException import ParsingException
from .query import Condition, From, GroupBy, Having, Join, OrderBy, Query, Select, Where


FILTER_WORDS = {'where', 'having', 'dont'}
# The right-hand side is the corresponding negated operator.
COMPARISONS = {'>': '<=', '<': '>=', '>=': '<', '<=': '>', '!=': '=', '<>': '=', '=': '!='}


class SelectParser(Thread):
    def __init__(self, columns_of_select, tables_of_from, phrase, count_keywords, sum_keywords, average_keywords,
                 max_keywords, min_keywords, distinct_keywords, database_dico, database_object):
        Thread.__init__(self)
        self.select_objects = []
        self.columns_of_select = columns_of_select
        self.tables_of_from = tables_of_from
        self.phrase = phrase
        self.count_keywords = count_keywords
        self.sum_keywords = sum_keywords
        self.average_keywords = average_keywords
        self.max_keywords = max_keywords
        self.min_keywords = min_keywords
        self.distinct_keywords = distinct_keywords
        self.database_dico = database_dico
        self.database_object = database_object

    def get_tables_of_column(self, column):
        tmp_table = []
        for table in self.database_dico:
            if column in self.database_dico[table]:
                tmp_table.append(table)
        return tmp_table

    def get_column_name_with_alias_table(self, column, table_of_from):
        one_table_of_column = self.get_tables_of_column(column)[0]
        tables_of_column = self.get_tables_of_column(column)
        if table_of_from in tables_of_column:
            return str(table_of_from) + '.' + str(column)
        else:
            return str(one_table_of_column) + '.' + str(column)

    def _operations(self, phrase):
        # Match complete phrases such as "how many" and "plus grand".
        # A substring match would also interpret "account" as COUNT.
        words = [word.lower() for word in phrase]
        operations = []
        groups = [('COUNT', self.count_keywords), ('AVG', self.average_keywords),
                  ('MAX', self.max_keywords), ('MIN', self.min_keywords),
                  ('SUM', self.sum_keywords), ('DISTINCT', self.distinct_keywords)]
        for index in range(len(words)):
            for operation, keywords in groups:
                if operation in operations:
                    continue
                for keyword in keywords:
                    parts = keyword.split()
                    if parts and words[index:index + len(parts)] == parts:
                        operations.append(operation)
                        break
        return operations

    def column_operations(self, phrase):
        operations = self._operations(phrase)
        distinct = ['DISTINCT'] if 'DISTINCT' in operations else []
        return [[op] + distinct for op in operations if op != 'DISTINCT'] or [distinct]

    def run(self):
        # Deduplicate the schema lookup, never the positions in the sentence.
        # The same column may have several distinct aggregates.
        aliases = {}
        for name in dict.fromkeys(self.columns_of_select):
            aliases[name] = name
            for alias in self.database_object.get_column_with_this_name(name).equivalences:
                aliases.setdefault(alias, name)

        selections = []
        start = 0
        for index, word in enumerate(self.phrase):
            if word not in aliases:
                continue
            for operations in self.column_operations(self.phrase[start:index]):
                selections.append((aliases[word], operations))
            start = index + 1

        for table in self.tables_of_from:
            select = Select()
            if not selections:
                select.add_column(None, ['COUNT'] if 'COUNT' in self._operations(self.phrase) else [])
            for column, operations in selections:
                select.add_column(self.get_column_name_with_alias_table(column, table), operations)
            self.select_objects.append(select)

    def join(self):
        Thread.join(self)
        return self.select_objects


class FromParser(Thread):
    def __init__(self, tables_of_from, columns_of_select, columns_of_where, database_object):
        Thread.__init__(self)
        self.queries = []
        self.tables_of_from = tables_of_from
        self.columns_of_select = columns_of_select
        self.columns_of_where = columns_of_where

        self.database_object = database_object
        self.database_dico = self.database_object.get_tables_into_dictionary()

    def get_tables_of_column(self, column):
        tmp_table = []
        for table in self.database_dico:
            if column in self.database_dico[table]:
                tmp_table.append(table)
        return tmp_table

    def intersect(self, a, b):
        return list(set(a) & set(b))

    def difference(self, a, b):
        differences = []
        for _list in a:
            if _list not in b:
                differences.append(_list)
        return differences

    def is_direct_join_is_possible(self, table_src, table_trg):
        fk_column_of_src_table = self.database_object.get_foreign_keys_of_table(table_src)
        fk_column_of_trg_table = self.database_object.get_foreign_keys_of_table(table_trg)

        for column in fk_column_of_src_table:
            if column.is_foreign()['foreign_table'] == table_trg:
                return [(table_src, column.name), (table_trg, column.is_foreign()['foreign_column'])]

        for column in fk_column_of_trg_table:
            if column.is_foreign()['foreign_table'] == table_src:
                return [(table_src, column.is_foreign()['foreign_column']), (table_trg, column.name)]

                # pk_table_src = self.database_object.get_primary_key_names_of_table(table_src)
                # pk_table_trg = self.database_object.get_primary_key_names_of_table(table_trg)
                # match_pk_table_src_with_table_trg = self.intersect(pk_table_src, self.database_dico[table_trg])
                # match_pk_table_trg_with_table_src = self.intersect(pk_table_trg, self.database_dico[table_src])

                # if len(match_pk_table_src_with_table_trg) >= 1:
                #     return [(table_trg, match_pk_table_src_with_table_trg[0]), (table_src, match_pk_table_src_with_table_trg[0])]
                # elif len(match_pk_table_trg_with_table_src) >= 1:
                # return [(table_trg, match_pk_table_trg_with_table_src[0]),
                # (table_src, match_pk_table_trg_with_table_src[0])]

    def get_all_direct_linked_tables_of_a_table(self, table_src):
        links = []
        for table_trg in self.database_dico:
            if table_trg != table_src:
                link = self.is_direct_join_is_possible(table_src, table_trg)
                if link is not None:
                    links.append(link)
        return links

    def is_join(self, historic, table_src, table_trg):
        historic = historic
        links = self.get_all_direct_linked_tables_of_a_table(table_src)

        differences = []
        for join in links:
            if join[0][0] not in historic:
                differences.append(join)
        links = differences

        for join in links:
            if join[1][0] == table_trg:
                return [0, join]

        path = []
        historic.append(table_src)

        for join in links:
            result = [1, self.is_join(historic, join[1][0], table_trg)]
            if result[1] != []:
                if result[0] == 0:
                    path.append(result[1])
                    path.append(join)
                else:
                    path = result[1]
                    path.append(join)
        return path

    def get_link(self, table_src, table_trg):
        path = self.is_join([], table_src, table_trg)
        if len(path) > 0:
            path.pop(0)
            path.reverse()
        return path

    def unique(self, _list):
        return [list(x) for x in set(tuple(x) for x in _list)]

    def unique_ordered(self, _list):
        frequency = []
        for element in _list:
            if element not in frequency:
                frequency.append(element)
        return frequency

    def run(self):
        self.queries = []

        for table_of_from in self.tables_of_from:
            links = []
            query = Query()
            query.set_from(From(table_of_from))
            join_object = Join()

            for column in self.columns_of_select:
                if column not in self.database_dico[table_of_from]:
                    foreign_table = self.get_tables_of_column(column)[0]
                    join_object.add_table(foreign_table)
                    link = self.get_link(table_of_from, foreign_table)

                    if not link:
                        self.queries = ParsingException(
                            "There is at least column `" + column + "` that is unreachable from table `" + table_of_from.upper() + "`!")
                        return
                    else:
                        links.extend(link)

            for column in self.columns_of_where:
                if column not in self.database_dico[table_of_from]:
                    foreign_table = self.get_tables_of_column(column)[0]
                    join_object.add_table(foreign_table)
                    link = self.get_link(table_of_from, foreign_table)

                    if not link:
                        self.queries = ParsingException(
                            "There is at least column `" + column + "` that is unreachable from table `" + table_of_from.upper() + "`!")
                        return
                    else:
                        links.extend(link)

            join_object.set_links(self.unique_ordered(links))
            query.set_join(join_object)
            self.queries.append(query)

    def join(self):
        Thread.join(self)
        return self.queries


class WhereParser(Thread):
    def __init__(self, phrases, tables_of_from, columns_of_values_of_where, count_keywords, sum_keywords,
                 average_keywords, max_keywords, min_keywords, greater_keywords, less_keywords, between_keywords,
                 negation_keywords, junction_keywords, disjunction_keywords, like_keywords, distinct_keywords,
                 database_dico, database_object):
        Thread.__init__(self)
        self.where_objects = []
        self.phrases = phrases
        self.tables_of_from = tables_of_from
        self.columns_of_values_of_where = columns_of_values_of_where
        self.count_keywords = count_keywords
        self.sum_keywords = sum_keywords
        self.average_keywords = average_keywords
        self.max_keywords = max_keywords
        self.min_keywords = min_keywords
        self.greater_keywords = greater_keywords
        self.less_keywords = less_keywords
        self.between_keywords = between_keywords
        self.negation_keywords = negation_keywords
        self.junction_keywords = junction_keywords
        self.disjunction_keywords = disjunction_keywords
        self.like_keywords = like_keywords
        self.distinct_keywords = distinct_keywords
        self.database_dico = database_dico
        self.database_object = database_object

    def get_tables_of_column(self, column):
        tmp_table = []
        for table in self.database_dico:
            if column in self.database_dico[table]:
                tmp_table.append(table)
        return tmp_table

    def get_column_name_with_alias_table(self, column, table_of_from):
        one_table_of_column = self.get_tables_of_column(column)[0]
        tables_of_column = self.get_tables_of_column(column)
        if table_of_from in tables_of_column:
            return str(table_of_from) + '.' + str(column)
        else:
            return str(one_table_of_column) + '.' + str(column)

    def intersect(self, a, b):
        return list(set(a) & set(b))

    def predict_operation_type(self, previous_column_offset, current_column_offset):
        # A comparator in the preceding condition can also be the name of
        # an aggregate (e.g. French "plus grand"). Only inspect this term.
        boundaries = self.junction_keyword_offset + self.disjunction_keyword_offset
        start = max((i + 1 for i in boundaries if previous_column_offset < i < current_column_offset),
                    default=previous_column_offset)
        interval_offset = list(range(start, current_column_offset))
        if (len(self.intersect(interval_offset, self.count_keyword_offset)) >= 1):
            return 'COUNT'
        elif (len(self.intersect(interval_offset, self.sum_keyword_offset)) >= 1):
            return 'SUM'
        elif (len(self.intersect(interval_offset, self.average_keyword_offset)) >= 1):
            return 'AVG'
        elif (len(self.intersect(interval_offset, self.max_keyword_offset)) >= 1):
            return 'MAX'
        elif (len(self.intersect(interval_offset, self.min_keyword_offset)) >= 1):
            return 'MIN'
        else:
            return None

    def predict_operator(self, current_column_offset, next_column_offset):
        def found(offsets):
            return any(current_column_offset <= index < next_column_offset for index in offsets)

        negated = found(self.negation_keyword_offset)
        for offset, symbol in self.comparison_symbols.items():
            if current_column_offset <= offset < next_column_offset:
                return COMPARISONS[symbol] if negated else symbol
        if found(self.between_keyword_offset):
            return 'NOT BETWEEN' if negated else 'BETWEEN'
        if found(self.less_keyword_offset):
            return '>=' if negated else '<'
        if found(self.greater_keyword_offset):
            return '<=' if negated else '>'
        if found(self.like_keyword_offset):
            return 'NOT LIKE' if negated else 'LIKE'
        return '!=' if negated else '='

    def predict_junction(self, previous_column_offset, current_column_offset):
        if any(previous_column_offset < index < current_column_offset for index in self.disjunction_keyword_offset):
            return 'OR'
        return 'AND'

    def run(self):
        columns_of_where = []
        column_offset = []
        self.count_keyword_offset = []
        self.sum_keyword_offset = []
        self.average_keyword_offset = []
        self.max_keyword_offset = []
        self.min_keyword_offset = []
        self.greater_keyword_offset = []
        self.less_keyword_offset = []
        self.between_keyword_offset = []
        self.junction_keyword_offset = []
        self.disjunction_keyword_offset = []
        self.negation_keyword_offset = []
        self.like_keyword_offset = []
        self.distinct_keyword_offset = []
        self.comparison_symbols = {}

        keyword_groups = [
            (getattr(self, name + '_keywords'), getattr(self, name + '_keyword_offset'))
            for name in ('count', 'sum', 'average', 'max', 'min', 'greater', 'less',
                         'between', 'junction', 'disjunction', 'negation', 'like', 'distinct')
        ]
        for phrase in self.phrases:
            lower = [word.lower() for word in phrase]
            for i in range(0, len(phrase)):
                for table_name in self.database_dico:
                    columns = self.database_object.get_table_by_name(table_name).get_columns()
                    for column in columns:
                        if (phrase[i] == column.name) or (phrase[i] in column.equivalences):
                            columns_of_where.append(column.name)
                            column_offset.append(i)
                            break
                    else:
                        continue
                    break

                if phrase[i] in COMPARISONS:
                    self.comparison_symbols[i] = phrase[i]

                # Match complete words at every position. The first occurrence
                # of "or" inside "score" must not hide a later OR connector.
                for keywords, offsets in keyword_groups:
                    for keyword in keywords:
                        parts = keyword.split()
                        if parts and lower[i:i + len(parts)] == parts:
                            offsets.append(i)
                            break

        for table_of_from in self.tables_of_from:
            where_object = Where()
            for i in range(0, len(column_offset)):
                current = column_offset[i]

                if i == 0:
                    previous = 0
                else:
                    previous = column_offset[i - 1]

                if i == (len(column_offset) - 1):
                    _next = float("inf")
                else:
                    _next = column_offset[i + 1]

                junction = self.predict_junction(previous, current)
                column = self.get_column_name_with_alias_table(columns_of_where[i], table_of_from)
                operation_type = self.predict_operation_type(previous, current)

                value = self.columns_of_values_of_where[i] if i < len(self.columns_of_values_of_where) else None
                operator = self.predict_operator(current, _next)
                if value == "NULL":
                    if operator not in ("=", "!=", "<>"):
                        raise ParsingException("NULL needs an equality or inequality comparison.")
                    operator = "IS" if operator == "=" else "IS NOT"
                distinct = operation_type is not None and any(
                    previous <= offset < current for offset in self.distinct_keyword_offset)
                where_object.add_condition(junction, Condition(column, operation_type, operator, value, distinct))
            self.where_objects.append(where_object)

    def join(self):
        Thread.join(self)
        return self.where_objects


class GroupByParser(Thread):
    def __init__(self, phrases, tables_of_from, database_dico, database_object):
        Thread.__init__(self)
        self.group_by_objects = []
        self.phrases = phrases
        self.tables_of_from = tables_of_from
        self.database_dico = database_dico
        self.database_object = database_object

    def get_tables_of_column(self, column):
        tmp_table = []
        for table in self.database_dico:
            if column in self.database_dico[table]:
                tmp_table.append(table)
        return tmp_table

    def get_column_name_with_alias_table(self, column, table_of_from):
        one_table_of_column = self.get_tables_of_column(column)[0]
        tables_of_column = self.get_tables_of_column(column)
        if table_of_from in tables_of_column:
            return str(table_of_from) + '.' + str(column)
        else:
            return str(one_table_of_column) + '.' + str(column)

    def run(self):
        for table_of_from in self.tables_of_from:
            group_by_object = GroupBy()
            for phrase in self.phrases:
                for i in range(0, len(phrase)):
                    for table_name in self.database_dico:
                        columns = self.database_object.get_table_by_name(table_name).get_columns()
                        for column in columns:
                            if (phrase[i] == column.name) or (phrase[i] in column.equivalences):
                                column_with_alias = self.get_column_name_with_alias_table(column.name, table_of_from)
                                group_by_object.add_column(column_with_alias)
            self.group_by_objects.append(group_by_object)

    def join(self):
        Thread.join(self)
        return self.group_by_objects


class OrderByParser(Thread):
    def __init__(self, phrases, tables_of_from, asc_keywords, desc_keywords, database_dico, database_object,
                 column_operations=None):
        Thread.__init__(self)
        self.order_by_objects = []
        self.column_operations = column_operations
        self.phrases = phrases
        self.tables_of_from = tables_of_from
        self.asc_keywords = asc_keywords
        self.desc_keywords = desc_keywords
        self.database_dico = database_dico
        self.database_object = database_object

    def get_tables_of_column(self, column):
        tmp_table = []
        for table in self.database_dico:
            if column in self.database_dico[table]:
                tmp_table.append(table)
        return tmp_table

    def get_column_name_with_alias_table(self, column, table_of_from):
        one_table_of_column = self.get_tables_of_column(column)[0]
        tables_of_column = self.get_tables_of_column(column)
        if table_of_from in tables_of_column:
            return str(table_of_from) + '.' + str(column)
        else:
            return str(one_table_of_column) + '.' + str(column)

    def intersect(self, a, b):
        return list(set(a) & set(b))

    def predict_order(self, phrase):
        if (len(self.intersect(phrase, self.desc_keywords)) >= 1):
            return 'DESC'
        else:
            return 'ASC'

    def run(self):
        aliases = {}
        for table_name in self.database_dico:
            for column in self.database_object.get_table_by_name(table_name).get_columns():
                aliases[column.name] = column.name
                for alias in column.equivalences:
                    aliases.setdefault(alias, column.name)
        for table in self.tables_of_from:
            order = OrderBy()
            for phrase in self.phrases:
                positions = [i for i, word in enumerate(phrase) if word in aliases]
                for index, position in enumerate(positions):
                    start = 0 if index == 0 else position
                    end = positions[index + 1] if index + 1 < len(positions) else len(phrase)
                    column = self.get_column_name_with_alias_table(aliases[phrase[position]], table)
                    direction = self.predict_order(phrase[start:end])
                    # The aggregate precedes its argument, while the direction
                    # normally follows it. Keep both local to this key.
                    prefix = phrase[positions[index - 1] + 1 if index else 0:position]
                    kinds = self.column_operations(prefix) if self.column_operations else [[]]
                    for kind in kinds:
                        order.add_column(column, direction, kind)
            self.order_by_objects.append(order)

    def join(self):
        Thread.join(self)
        return self.order_by_objects


class Parser:
    database_object = None
    database_dico = None

    count_keywords = []
    sum_keywords = []
    average_keywords = []
    max_keywords = []
    min_keywords = []
    junction_keywords = []
    disjunction_keywords = []
    greater_keywords = []
    less_keywords = []
    between_keywords = []
    order_by_keywords = []
    asc_keywords = []
    desc_keywords = []
    group_by_keywords = []
    negation_keywords = []
    equal_keywords = []
    like_keywords = []

    def __init__(self, database, config):
        self.database_object = database
        self.database_dico = self.database_object.get_tables_into_dictionary()

        self.count_keywords = config.get_count_keywords()
        self.sum_keywords = config.get_sum_keywords()
        self.average_keywords = config.get_avg_keywords()
        self.max_keywords = config.get_max_keywords()
        self.min_keywords = config.get_min_keywords()
        self.junction_keywords = config.get_junction_keywords()
        self.disjunction_keywords = config.get_disjunction_keywords()
        self.greater_keywords = config.get_greater_keywords()
        self.less_keywords = config.get_less_keywords()
        self.between_keywords = config.get_between_keywords()
        self.order_by_keywords = config.get_order_by_keywords()
        self.asc_keywords = config.get_asc_keywords() + ['asc']
        self.desc_keywords = config.get_desc_keywords() + ['desc']
        self.group_by_keywords = config.get_group_by_keywords()
        self.negation_keywords = config.get_negation_keywords()
        self.equal_keywords = config.get_equal_keywords()
        self.like_keywords = config.get_like_keywords()
        self.distinct_keywords = config.get_distinct_keywords()

    @staticmethod
    def _myCmp(s1,s2):
        if len(s1.split()) == len(s2.split()) :
            if len(s1) >= len(s2) :
                return 1
            else:
                return -1
        else:
            if len(s1.split()) >= len(s2.split()):
                return 1
            else:
                return -1


    @classmethod
    def transformation_sort(cls,transition_list):
        # Sort on basis of two keys split length and then token lengths in the respective priority.
        return sorted(transition_list, key=functools.cmp_to_key(cls._myCmp),reverse=True)


    def remove_accents(self, string):
        nkfd_form = unicodedata.normalize('NFKD', str(string))
        return "".join([c for c in nkfd_form if not unicodedata.combining(c)])

    @staticmethod
    def _literal(token, like=False):
        if token.lower() == "null":
            if like:
                raise ParsingException("NULL cannot be a LIKE pattern.")
            return "NULL"
        if token.startswith(("'", '"')):
            quote = token[0]
            if len(token) < 2 or not token.endswith(quote):
                raise ParsingException("Unclosed quoted value.")
            token = token[1:-1].replace(quote * 2, quote)
        elif re.fullmatch(r"[+-]?[0-9]+,[0-9]+", token):
            token = token.replace(",", ".")
        text = token.lower().replace("'", "''")
        return "'%" + text + "%'" if like else "'" + text + "'"

    def _extract_values(self, sentence, stopwords_filter):
        # Read a literal only after a column and a complete operator. Removing
        # it from the grammar keeps quoted schema names and keywords literal.
        tokens = re.findall(
            r"""'(?:''|[^'])*'|"(?:""|[^"])*"|[+-]?[0-9]+,[0-9]+(?=[\s,]|$)|[^\s,:=!?<>]+|>=|<=|!=|<>|[:=<>]""",
            self.remove_accents(sentence.strip().rstrip('?!;., ')),
        )
        lower = [token.lower() for token in tokens]
        operators = (self.equal_keywords + self.like_keywords + self.greater_keywords +
                     self.less_keywords + self.negation_keywords + self.between_keywords + [':'] + list(COMPARISONS))
        patterns = sorted((op.split() for op in operators if op), key=len, reverse=True)
        tables = set()
        columns = set()
        for table_name in self.database_dico:
            table = self.database_object.get_table_by_name(table_name)
            tables.update([table.name] + list(table.equivalences))
            for column in table.get_columns():
                columns.update([column.name] + list(column.equivalences))

        schema = {name.lower(): name for name in sorted(tables | columns)}
        delimiters = set(self.junction_keywords + self.disjunction_keywords +
                         self.order_by_keywords + self.group_by_keywords) | FILTER_WORDS
        ignored = set()
        if stopwords_filter is not None:
            # Filtering the original sentence would remove "between", "and",
            # or even a complete quoted value before parsing it.
            keywords = (operators + list(delimiters) + self.count_keywords + self.sum_keywords +
                        self.average_keywords + self.max_keywords + self.min_keywords +
                        self.asc_keywords + self.desc_keywords + self.distinct_keywords)
            required = {word for keyword in keywords for word in keyword.split()}
            ignored = set(stopwords_filter.get_stopword_list()) - required - set(schema)
        grammar = []
        values = []
        in_table = False
        has_column = False
        i = 0
        while i < len(tokens):
            if has_column:
                # A copula or negation may precede the actual comparison, as
                # in "is not greater than" or "est entre".
                comparisons = []
                while i < len(tokens):
                    match = next((p for p in patterns if lower[i:i + len(p)] == p), None)
                    if match is None:
                        break
                    comparison = ' '.join(match)
                    comparisons.append(comparison)
                    i += len(match)
                    # In "less than or equal to" the OR belongs to this
                    # comparison, not to the following predicate.
                    if (comparison in self.less_keywords + self.greater_keywords
                            and i < len(lower) and lower[i] in self.disjunction_keywords):
                        equal = next((p for p in patterns if ' '.join(p) in self.equal_keywords
                                      and lower[i + 1:i + 1 + len(p)] == p), None)
                        if equal:
                            match = ['<=' if comparison in self.less_keywords else '>=']
                            i += 1 + len(equal)
                    grammar.extend(match)
                if comparisons:
                    explicit = set(COMPARISONS).union(self.less_keywords, self.greater_keywords,
                                                      self.between_keywords, self.like_keywords)
                    if sum(op in explicit for op in comparisons) > 1:
                        raise ParsingException("Conflicting comparison operators.")
                    if i >= len(tokens) or lower[i] in delimiters:
                        raise ParsingException("Missing comparison value.")
                    if any(op in self.between_keywords for op in comparisons):
                        if (i + 2 >= len(tokens) or lower[i + 1] not in self.junction_keywords or
                                lower[i + 2] in delimiters):
                            raise ParsingException("BETWEEN needs two values joined by AND.")
                        if "null" in (lower[i], lower[i + 2]):
                            raise ParsingException("NULL cannot be a BETWEEN bound.")
                        values.append([self._literal(tokens[i]), self._literal(tokens[i + 2])])
                        i += 3
                    else:
                        like = any(op in self.like_keywords for op in comparisons)
                        values.append(self._literal(tokens[i], like))
                        i += 1
                    has_column = False
                    continue

            words = re.findall(r'\w+', tokens[i])
            for word in words:
                if word.lower() in ignored:
                    continue
                if word not in tables and word not in columns:
                    word = schema.get(word.lower(), word.lower())
                grammar.append(word)
                if word in tables:
                    in_table = True
                elif in_table and word in columns:
                    has_column = True
            i += 1
        if values and grammar[-1] in self.junction_keywords + self.disjunction_keywords:
            raise ParsingException("Missing condition after a conjunction.")
        return grammar, values

    def _apply_filters(self, query, filters):
        conditions = filters.get_conditions()
        if not any(condition.column_type for _, condition in conditions):
            query.set_where(filters)
            return
        if not query.group_by.get_columns() and not query.select.has_aggregate():
            raise ParsingException("An aggregate condition needs a grouped or aggregate query.")
        if (any(not condition.column_type for _, condition in conditions)
                and any(junction == 'OR' for junction, _ in conditions)):
            raise ParsingException("Cannot mix row and aggregate conditions with OR.")

        rows, groups = Where(), Having()
        for junction, condition in conditions:
            if not condition.column_type:
                rows.add_condition(junction, condition)
                continue
            # Aggregate expressions have no column affinity in SQLite.
            # AVG(score) > '5' compares numbers with text instead of values.
            table, field = condition.column.rsplit('.', 1)
            column = self.database_object.get_table_by_name(table).get_column_by_name(field)
            if condition.value != "NULL" and (
                    condition.column_type in ('COUNT', 'SUM', 'AVG') or column.type not in ('string', 'date')):
                if isinstance(condition.value, list):
                    condition.value = [self._numeric_bound(bound) for bound in condition.value]
                else:
                    condition.value = self._numeric_bound(condition.value)
            groups.add_condition(junction, condition)
        query.set_where(rows)
        query.set_having(groups)

    @staticmethod
    def _numeric_bound(value):
        match = re.fullmatch(r"'([+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+))'", value)
        if not match:
            raise ParsingException("Numeric aggregate comparisons need numeric values.")
        return match.group(1)

    def parse_sentence(self, sentence, stopwordsFilter=None):
        number_of_table = 0
        number_of_select_column = 0
        number_of_where_column = 0
        last_table_position = 0
        columns_of_select = []
        columns_of_where = []

        words, columns_of_values_of_where = self._extract_values(sentence, stopwordsFilter)

        tables_of_from = []
        select_phrase = ''
        from_phrase = ''
        where_phrase = ''

        for i in range(0, len(words)):
            for table_name in self.database_dico:
                if (words[i] == table_name) or (
                            words[i] in self.database_object.get_table_by_name(table_name).equivalences):
                    if number_of_table == 0:
                        select_phrase = words[:i]
                    tables_of_from.append(table_name)
                    number_of_table += 1
                    last_table_position = i

                columns = self.database_object.get_table_by_name(table_name).get_columns()
                for column in columns:
                    if (words[i] == column.name) or (words[i] in column.equivalences):
                        if number_of_table == 0:
                            columns_of_select.append(column.name)
                            number_of_select_column += 1
                        else:
                            if number_of_where_column == 0:
                                from_phrase = words[len(select_phrase):last_table_position + 1]
                            columns_of_where.append(column.name)
                            number_of_where_column += 1
                        break
                    else:
                        if (number_of_table != 0) and (number_of_where_column == 0) and (i == (len(words) - 1)):
                            from_phrase = words[len(select_phrase):last_table_position + 1]

        where_phrase = words[len(select_phrase) + len(from_phrase):]

        if (number_of_select_column + number_of_table + number_of_where_column) == 0:
            raise ParsingException("No keyword found in sentence!")

        if len(tables_of_from) > 0:
            from_phrases = []
            previous_index = 0
            for i in range(0, len(from_phrase)):
                for table in tables_of_from:
                    if (from_phrase[i] == table) or (
                                from_phrase[i] in self.database_object.get_table_by_name(table).equivalences):
                        from_phrases.append(from_phrase[previous_index:i + 1])
                        previous_index = i + 1

            last_junction_word_index = -1

            for i in range(0, len(from_phrases)):
                number_of_junction_words = 0
                number_of_disjunction_words = 0

                for word in from_phrases[i]:
                    if word in self.junction_keywords:
                        number_of_junction_words += 1
                    if word in self.disjunction_keywords:
                        number_of_disjunction_words += 1

                if (number_of_junction_words + number_of_disjunction_words) > 0:
                    last_junction_word_index = i

            if last_junction_word_index == -1:
                from_phrase = sum(from_phrases[:1], [])
                where_phrase = sum(from_phrases[1:], []) + where_phrase
            else:
                from_phrase = sum(from_phrases[:last_junction_word_index + 1], [])
                where_phrase = sum(from_phrases[last_junction_word_index + 1:], []) + where_phrase

        real_tables_of_from = []

        for word in from_phrase:
            for table in tables_of_from:
                if (word == table) or (word in self.database_object.get_table_by_name(table).equivalences):
                    real_tables_of_from.append(table)

        tables_of_from = real_tables_of_from

        if len(tables_of_from) == 0:
            raise ParsingException("No table name found in sentence!")

        # Keep each ordering phrase separate. Aggregate predicates may
        # follow the grouping keys, as in "group by dept having sum score".
        filters = []
        group_by_phrase = []
        order_by_phrase = []
        current = filters
        for word in where_phrase:
            if word in self.group_by_keywords:
                current = []
                group_by_phrase.append(current)
            elif word in self.order_by_keywords:
                current = []
                order_by_phrase.append(current)
            elif word == 'having' and current is not filters:
                current = filters
                if current:
                    current.extend(self.junction_keywords[:1])
            current.append(word)

        # Unrecognized or missing conditions must not broaden a query. The
        # conjunction within a BETWEEN has already been consumed as a value.
        for index, word in enumerate(filters):
            if word in FILTER_WORDS:
                connectors = set(self.junction_keywords + self.disjunction_keywords)
                terms = 1 + sum(token in connectors for token in filters[index + 1:])
                if terms > len(columns_of_values_of_where):
                    raise ParsingException("Missing or unknown condition column.")
                break

        select_parser = SelectParser(columns_of_select, tables_of_from, select_phrase, self.count_keywords,
                                     self.sum_keywords, self.average_keywords, self.max_keywords, self.min_keywords,
                                     self.distinct_keywords, self.database_dico, self.database_object)
        from_parser = FromParser(tables_of_from, columns_of_select, columns_of_where, self.database_object)
        where_parser = WhereParser([filters], tables_of_from, columns_of_values_of_where,
                                   self.count_keywords, self.sum_keywords, self.average_keywords, self.max_keywords,
                                   self.min_keywords, self.greater_keywords, self.less_keywords,
                                   self.between_keywords, self.negation_keywords, self.junction_keywords,
                                   self.disjunction_keywords, self.like_keywords, self.distinct_keywords,
                                   self.database_dico, self.database_object)
        group_by_parser = GroupByParser(group_by_phrase, tables_of_from, self.database_dico, self.database_object)
        order_by_parser = OrderByParser(order_by_phrase, tables_of_from, self.asc_keywords, self.desc_keywords,
                                        self.database_dico, self.database_object, select_parser.column_operations)

        # Run the CPU-only passes in the calling thread. Launching five
        # threads per sentence hid exceptions and could leave partial clauses.
        from_parser.run()
        queries = from_parser.queries
        if isinstance(queries, ParsingException):
            raise queries
        select_parser.run()
        where_parser.run()
        group_by_parser.run()
        order_by_parser.run()

        for i in range(0, len(queries)):
            query = queries[i]
            query.set_select(select_parser.select_objects[i])
            for _, condition in where_parser.where_objects[i].get_conditions():
                if condition.value is None:
                    raise ParsingException("Missing comparison value for " + condition.column + ".")
            query.set_group_by(group_by_parser.group_by_objects[i])
            query.set_order_by(order_by_parser.order_by_objects[i])
            if group_by_phrase and not query.group_by.get_columns():
                raise ParsingException("Missing GROUP BY column.")
            if order_by_phrase and not query.order_by.get_columns():
                raise ParsingException("Missing ORDER BY column.")
            if (query.order_by.has_aggregate() and not query.group_by.get_columns()
                    and not query.select.has_aggregate()):
                raise ParsingException("An aggregate ordering needs a grouped or aggregate query.")
            self._apply_filters(query, where_parser.where_objects[i])

        return queries
