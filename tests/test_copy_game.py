"""copy_problems: every post names its OWN game and no other (owner 6 Dec). py tests/test_copy_game.py"""
import os
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import _ident  # noqa: E402,F401
from clipbot import common  # noqa: E402

os.environ["CLIPBOT_GTA6_ONLY"] = "1"
U = "Uncharted: Drake's Fortune"


def p(game, title, tags, **kw):
    return common.copy_problems({"game": game, "title": title, "hashtags": tags, **kw})


G = ["#GTA6", "#GTAVI", "#Boat"]
D = ["#Uncharted", "#UnchartedDrakesFortune", "#Boat"]
ok = [p("GTA 6", "GTA 6: Boat", G), p("", "GTA 6: Boat", G), p(U, U + ": Boat", D), p("GTA 6", "GTA 6: Into Uncharted Waters", G),
      p("Cyberpunk 2077", "Cyberpunk 2077: Boat", ["#Cyberpunk2077"]), p("Some New Game", "Some New Game: Boat", ["#SomeNewGame"])]
bad = [p("", U + ": Boat", D), p("GTA 6", "GTA 6: Boat", ["#GTA6"]), p("GTA 6", "GTA 6: Boat", G + ["#Uncharted"]), p(U, U + ": Boat", D + ["#GTA6"]),
       p(U, "GTA 6: Boat", D), p(U, U + ": Boat", ["#Boat"]), p(U, U + ": Boat", D, x_text="lol #gtav"), p("GTA 6", "GTA 6: Boat", G + ["#gtav"]),
       p(U, U + ": Boat", D + ["#Cyberpunk2077"]), p("Cyberpunk 2077", "Cyberpunk 2077: Boat", ["#Cyberpunk2077", "#GTA6"]), p(U, U + ": Boat", [])]
assert not any(ok), ok
assert all(bad), bad
print("ok")
