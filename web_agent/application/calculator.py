"""Bounded arithmetic interpreter; only explicit AST nodes and math functions."""
import ast
import math
import operator

from ..domain import ToolDefinition, ToolError

FUNCTIONS = {name: (getattr(math, name), low, high) for name, low, high in (
    ('sqrt',1,1), ('sin',1,1), ('cos',1,1), ('tan',1,1), ('asin',1,1),
    ('acos',1,1), ('atan',1,1), ('log',1,2), ('log10',1,1), ('exp',1,1),
    ('floor',1,1), ('ceil',1,1))}
FUNCTIONS.update({'abs': (abs,1,1), 'round': (round,1,2), 'min': (min,2,8), 'max': (max,2,8)})
OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
             ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
             ast.Pow: operator.pow}
DEFINITION = ToolDefinition('calculator',
    'Calculate arithmetic with + - * / // % **, parentheses, pi/e/tau, sqrt, sin/cos/tan (radians), '
    'asin/acos/atan, log(x[,base]), log10, exp, floor/ceil, abs, round, min/max. No variables or code.',
    {'type':'object','properties':{'expression':{'type':'string','minLength':1,'maxLength':400}},
     'required':['expression'],'additionalProperties':False})


def calculate(arguments, token):
    expression = arguments['expression'].strip()
    def bounded(value):
        if type(value) not in (int,float) or not math.isfinite(value) or abs(value) > 1e100:
            raise ValueError('numeric limit')
        return value
    try:
        tree = ast.parse(expression, mode='eval')
        if sum(1 for _ in ast.walk(tree)) > 100:
            raise ValueError('node limit')
        def visit(node, depth=0):
            token.check()
            if depth > 20:
                raise ValueError('depth limit')
            if isinstance(node, ast.Constant) and type(node.value) in (int,float):
                return bounded(node.value)
            if isinstance(node, ast.Name) and node.id in ('pi','e','tau'):
                return getattr(math,node.id)
            if isinstance(node, ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):
                return bounded((1 if isinstance(node.op,ast.UAdd) else -1)*visit(node.operand,depth+1))
            if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
                left,right=visit(node.left,depth+1),visit(node.right,depth+1)
                if isinstance(node.op,ast.Pow) and abs(right)>100:
                    raise ValueError('exponent limit')
                return bounded(OPERATORS[type(node.op)](left,right))
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in FUNCTIONS and not node.keywords:
                function,low,high=FUNCTIONS[node.func.id]
                if not low<=len(node.args)<=high:
                    raise ValueError('arity')
                args=[visit(arg,depth+1) for arg in node.args]
                if node.func.id=='round' and len(args)==2 and (type(args[1]) is not int or abs(args[1])>100):
                    raise ValueError('round precision')
                return bounded(function(*args))
            raise ValueError('unsupported expression')
        return {'expression':expression,'result':visit(tree.body)}
    except (SyntaxError,ValueError,TypeError,ArithmeticError,RecursionError):
        raise ToolError('invalid_expression','Invalid expression, mathematical domain, or calculation limit exceeded.') from None


def register_calculator(registry):
    registry.register(DEFINITION,calculate)
