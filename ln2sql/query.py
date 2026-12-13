import json
import os
import tempfile

from .constants import Color


def _columns(items):
    if len(items) == 1:
        return items[0]
    return {"columns": items} if items else {}


def write_queries(queries, filename):
    """Write one complete JSON document, even for multiple parsed queries."""
    results = [query.to_dict() for query in queries]
    payload = results[0] if len(results) == 1 else results
    content = json.dumps(payload, ensure_ascii=False, indent=2)
    # A reader must never see half a query, even if a concurrent export
    # fails. Keep the temporary file in the same directory for atomic replace.
    target = os.path.abspath(filename)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                         dir=os.path.dirname(target), delete=False) as output:
            temp_name = output.name
            output.write(content + "\n")
        os.replace(temp_name, target)
        temp_name = None
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass


class _JsonClause:
    def print_json(self, output):
        json.dump(self.to_dict(), output, ensure_ascii=False)



class Select(_JsonClause):
    def __init__(self):
        self.columns = []

    def add_column(self, column, column_type):
        if [column, column_type] not in self.columns:
            self.columns.append([column, column_type])

    def get_columns(self):
        return self.columns

    def get_just_column_name(self, column):
        return column.rsplit('.', 1)[-1]

    @staticmethod
    def aggregate(kind):
        return next((op for op in ('COUNT', 'AVG', 'SUM', 'MAX', 'MIN') if op in (kind or [])), None)

    def has_aggregate(self):
        return any(self.aggregate(kind) for _, kind in self.columns)

    @staticmethod
    def print_column(selection):
        column, kind = selection
        expression = '*' if column is None else str(column)
        aggregate = Select.aggregate(kind)
        if aggregate:
            distinct = 'DISTINCT ' if column is not None and 'DISTINCT' in kind else ''
            return (Color.BOLD + aggregate + '(' + distinct + Color.END + expression +
                    Color.BOLD + ')' + Color.END)
        return expression

    def __str__(self):
        # DISTINCT on ordinary columns applies once to the complete result
        # row. Inside an aggregate it applies only to that argument.
        distinct = any('DISTINCT' in (kind or []) and not self.aggregate(kind)
                       for _, kind in self.columns)
        prefix = 'SELECT DISTINCT ' if distinct else 'SELECT '
        return Color.BOLD + prefix + Color.END + ', '.join(map(self.print_column, self.columns))

    def to_dict(self):
        return _columns([
            {"column": "*" if name is None else self.get_just_column_name(str(name)),
             "type": " ".join(kind) if isinstance(kind, (list, tuple)) else kind}
            for name, kind in self.columns
        ])


class From(_JsonClause):
    table = ''

    def __init__(self, table=None):
        if table is not None:
            self.table = table
        else:
            self.table = ''

    def set_table(self, table):
        self.table = table

    def get_table(self):
        return self.table

    def __str__(self):
        return '\n' + Color.BOLD + 'FROM ' + Color.END + str(self.table)

    def to_dict(self):
        return {"table": str(self.table)} if self.table else {}


class Join(_JsonClause):
    tables = []
    links = []

    def __init__(self):
        self.tables = []
        self.links = []

    def add_table(self, table):
        if table not in self.tables:
            self.tables.append(table)

    def set_links(self, links):
        self.links = links

    def get_tables(self):
        return self.tables

    def get_links(self):
        return self.links

    def __str__(self):
        if len(self.links) >= 1:
            string = ''
            for i in range(0, len(self.links)):
                string += '\n' + Color.BOLD + 'INNER JOIN ' + Color.END + str(
                    self.links[i][1][0]) + '\n' + Color.BOLD + 'ON ' + Color.END + str(self.links[i][0][0]) + '.' + str(
                    self.links[i][0][1]) + ' = ' + str(self.links[i][1][0]) + '.' + str(self.links[i][1][1])
            return string
        elif len(self.tables) >= 1:
            if len(self.tables) == 1:
                return '\n' + Color.BOLD + 'NATURAL JOIN ' + Color.END + self.tables[0]
            else:
                string = '\n' + Color.BOLD + 'NATURAL JOIN ' + Color.END
                for i in range(0, len(self.tables)):
                    if i == (len(self.tables) - 1):
                        string += str(self.tables[i])
                    else:
                        string += str(self.tables[i]) + ', '
                return string
        else:
            return ''

    def to_dict(self):
        tables = [str(table) for table in self.tables]
        if len(tables) == 1:
            return {"table": tables[0]}
        return {"tables": tables} if tables else {}


class Condition(_JsonClause):
    column = ''
    column_type = ''
    operator = ''
    value = ''

    def __init__(self, column, column_type, operator, value, distinct=False):
        self.column = column
        self.column_type = column_type
        self.operator = operator
        self.value = value
        self.distinct = distinct

    def get_column(self):
        return self.column

    def get_column_type(self):
        return self.column_type

    def get_operator(self):
        return self.operator

    def get_value(self):
        return self.value

    def get_in_list(self):
        return [self.column, self.column_type, self.operator, self.value]

    def get_just_column_name(self, column):
        return column.rsplit('.', 1)[-1]

    def get_column_with_type_operation(self, column, column_type):
        if column_type is None:
            return self.column
        else:
            distinct = 'DISTINCT ' if self.distinct else ''
            return Color.BOLD + str(column_type) + '(' + distinct + Color.END + self.column + Color.BOLD + ')' + Color.END

    def get_pretty_operator(self, operator):
        return Color.BOLD + operator + Color.END

    def __str__(self):
        if self.operator in ('BETWEEN', 'NOT BETWEEN'):
            if not isinstance(self.value, (tuple, list)) or len(self.value) != 2:
                raise ValueError("BETWEEN needs exactly two values.")
            value = str(self.value[0]) + ' ' + Color.BOLD + 'AND' + Color.END + ' ' + str(self.value[1])
        else:
            value = str(self.value)
        return str(self.get_column_with_type_operation(self.column, self.column_type)) + ' ' + str(
            self.get_pretty_operator(self.operator)) + ' ' + value

    def to_dict(self):
        condition = {
            "column": self.get_just_column_name(str(self.column)),
            "operator": str(self.operator),
            "value": None if self.operator in ("IS", "IS NOT") and self.value == "NULL" else self.value,
        }
        if self.column_type:
            condition["type"] = str(self.column_type) + " DISTINCT" if self.distinct else self.column_type
        return condition


class Where(_JsonClause):
    keyword = 'WHERE'

    def __init__(self, clause=None):
        self.conditions = [] if clause is None else [[None, clause]]

    def add_condition(self, junction, clause):
        self.conditions.append([junction, clause])

    def get_conditions(self):
        return self.conditions

    def __str__(self):
        string = ''

        if len(self.conditions) >= 1:
            for i in range(0, len(self.conditions)):
                if i == 0:
                    string += '\n' + Color.BOLD + self.keyword + Color.END + ' ' + str(self.conditions[i][1])
                else:
                    string += '\n' + Color.BOLD + str(self.conditions[i][0]) + Color.END + ' ' + str(
                        self.conditions[i][1])

            return string
        else:
            return string

    def to_dict(self):
        conditions = []
        for junction, clause in self.conditions:
            if conditions:
                conditions.append({"operator": str(junction)})
            conditions.append(clause.to_dict())
        key = "condition" if len(conditions) == 1 else "conditions"
        return {key: conditions} if conditions else {}


class Having(Where):
    keyword = 'HAVING'


class GroupBy(_JsonClause):
    def __init__(self, column=None):
        self.set_column(column)

    def set_column(self, column):
        self.columns = [] if column is None else [column]

    def get_column(self):
        return self.columns[-1] if self.columns else None

    column = property(get_column, set_column)

    def add_column(self, column):
        if column not in self.columns:
            self.columns.append(column)

    def get_columns(self):
        return self.columns

    def get_just_column_name(self, column):
        return column.rsplit('.', 1)[-1]

    def __str__(self):
        if not self.columns:
            return ''
        return '\n' + Color.BOLD + 'GROUP BY ' + Color.END + ', '.join(map(str, self.columns))

    def to_dict(self):
        return _columns([{"column": self.get_just_column_name(str(column))} for column in self.columns])


class OrderBy(_JsonClause):
    columns = []

    def __init__(self):
        self.columns = []

    def add_column(self, column, order, kind=None):
        # Keep the original pair for ordinary keys.
        key = [column, order]
        if Select.aggregate(kind):
            key.append(kind)
        if key not in self.columns:
            self.columns.append(key)

    def get_columns(self):
        return self.columns

    def has_aggregate(self):
        return any(len(key) == 3 for key in self.columns)

    def __str__(self):
        if not self.columns:
            return ''
        terms = []
        for column, order, *kinds in self.columns:
            expression = Select.print_column((column, kinds[0] if kinds else []))
            terms.append(expression + ' ' + Color.BOLD + order + Color.END)
        return '\n' + Color.BOLD + 'ORDER BY ' + Color.END + ', '.join(terms)

    def to_dict(self):
        items = []
        for column, order, *kinds in self.columns:
            item = {"column": str(column), "order": str(order)}
            if kinds:
                item["type"] = " ".join(kinds[0])
            items.append(item)
        return _columns(items)


class Query():
    select = None
    _from = None
    join = None
    where = None
    group_by = None
    order_by = None

    def __init__(self, select=None, _from=None, join=None, where=None, group_by=None, order_by=None, having=None):
        self.having = having
        if select is not None:
            self.select = select
        else:
            self.select = None
        if _from is not None:
            self._from = _from
        else:
            self._from = None
        if join is not None:
            self.join = join
        else:
            self.join = None
        if where is not None:
            self.where = where
        else:
            self.where = None
        if group_by is not None:
            self.group_by = group_by
        else:
            self.group_by = None
        if order_by is not None:
            self.order_by = order_by
        else:
            self.order_by = None

    def set_select(self, select):
        self.select = select

    def get_select(self):
        return self.select

    def set_from(self, _from):
        self._from = _from

    def get_from(self):
        return self._from

    def set_join(self, join):
        self.join = join

    def get_join(self):
        return self.join

    def set_where(self, where):
        self.where = where

    def get_where(self):
        return self.where

    def set_group_by(self, group_by):
        self.group_by = group_by

    def get_group_by(self):
        return self.group_by

    def set_order_by(self, order_by):
        self.order_by = order_by

    def get_order_by(self):
        return self.order_by

    def set_having(self, having):
        self.having = having

    def get_having(self):
        return self.having

    def __str__(self):
        clauses = (self.select, self._from, self.join, self.where, self.group_by, self.having, self.order_by)
        return '\n' + ''.join(str(clause) for clause in clauses if clause is not None) + ';\n'

    def to_dict(self):
        clauses = {
            "select": self.select,
            "from": self._from,
            "join": self.join,
            "where": self.where,
            "group_by": self.group_by,
            "order_by": self.order_by,
        }
        if self.having is not None:
            clauses["having"] = self.having
        return {name: clause.to_dict() if clause is not None else {}
                for name, clause in clauses.items()}

    def print_json(self, filename="output.json"):
        write_queries([self], filename)
