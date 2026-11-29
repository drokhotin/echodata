"""Small expression language; never emits arbitrary workbook text as JavaScript."""
import json
import re

FUNCTIONS = {'SIN': 'sin', 'COS': 'cos', 'LOG': 'log', 'MAX': 'max', 'MIN': 'min',
             'ABS': 'abs', 'TRUNC': 'trunc', 'SQRT': 'sqrt'}
TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d*)?(?:[Ee][+-]?\d+)?|\.\d+(?:[Ee][+-]?\d+)?)|([A-Za-z_][A-Za-z0-9_]*)|('(?:[^'\\]|\\.)*')|(\*\*|<=|>=|==|!=|<>|&&|\|\||[()+*/%<>=!&|,^\-]))")
PRECEDENCE = {'|': 1, '||': 1, '&': 2, '&&': 2, '=': 3, '==': 3, '!=': 3, '<>': 3,
              '<': 4, '<=': 4, '>': 4, '>=': 4, '+': 5, '-': 5, '*': 6, '/': 6, '%': 6, '^': 8, '**': 8}
OPERATORS = {'=': '===', '==': '===', '!=': '!==', '<>': '!==', '&': '&&', '|': '||', '^': '**'}


def string_literal(value):
    encoded = json.dumps(str(value))
    for char in '<>{}':
        encoded = encoded.replace(char, f'\\u{ord(char):04x}')
    return encoded


class Expression:
    def __init__(self, text):
        self.tokens, self.references, self.position = [], [], 0
        text = text.replace('–', '-').strip()
        if len(text) > 4096:
            raise ValueError('Formula is too long')
        offset = 0
        while offset < len(text):
            match = TOKEN.match(text, offset)
            if not match:
                raise ValueError(f'Invalid formula near {text[offset:offset+20]!r}')
            self.tokens.append(next(group for group in match.groups() if group is not None))
            offset = match.end()
        if not self.tokens:
            raise ValueError('Empty formula')
        self.js = self.parse()
        if self.peek() is not None:
            raise ValueError(f'Unexpected token {self.peek()}')

    def peek(self):
        return self.tokens[self.position] if self.position < len(self.tokens) else None

    def take(self):
        value = self.peek()
        if value is None:
            raise ValueError('Incomplete formula')
        self.position += 1
        return value

    def parse(self, minimum=0):
        token = self.take()
        if token in {'+', '-', '!'}:
            left = f'({token}{self.parse(7)})'
        elif token == '(':
            left = self.parse()
            if self.take() != ')':
                raise ValueError('Unbalanced parentheses')
        elif token.startswith("'"):
            # Only quoted literal data, escaped with JSON before inserting in a script.
            left = string_literal(token[1:-1].replace("\\'", "'").replace('\\\\', '\\'))
        elif re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', token):
            if self.peek() == '(':
                if token not in FUNCTIONS:
                    raise ValueError(f'Unsupported function {token}')
                self.take()
                args = [self.parse()]
                while self.peek() == ',':
                    self.take()
                    args.append(self.parse())
                if self.take() != ')' or (token not in {'MIN', 'MAX'} and len(args) != 1):
                    raise ValueError(f'Invalid arguments for {token}')
                left = f'Math.{FUNCTIONS[token]}({", ".join(args)})'
            else:
                if token not in self.references:
                    self.references.append(token)
                left = token
        elif re.fullmatch(r'\d+(?:\.\d*)?(?:[Ee][+-]?\d+)?|\.\d+(?:[Ee][+-]?\d+)?', token):
            left = token
        else:
            raise ValueError(f'Unexpected token {token}')
        while self.peek() in PRECEDENCE and PRECEDENCE[self.peek()] >= minimum:
            op = self.take()
            right = self.parse(PRECEDENCE[op] + (0 if op in {'^', '**'} else 1))
            left = f'({left} {OPERATORS.get(op, op)} {right})'
        return left
