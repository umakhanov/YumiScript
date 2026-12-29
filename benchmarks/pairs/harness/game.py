"""Plays 19_game without a screen: a line "Right down" or "Right up" on standard input moves a key, every new text the game draws is printed."""
import collections
import sys
import threading

import pygame


def prepare():
    held = collections.defaultdict(bool)
    names = {"Right": pygame.K_RIGHT, "Left": pygame.K_LEFT}

    def listen():
        for line in sys.stdin:
            key, state = line.split()
            held[names[key]] = state == "down"

    pygame.key.get_pressed = lambda: held
    plain = pygame.font.Font
    shown = [None]

    class Font(plain):
        def render(self, text, *rest):
            if text != shown[0]:
                shown[0] = text
                print("TEXT", text, flush=True)
            return super().render(text, *rest)

    pygame.font.Font = Font
    threading.Thread(target=listen, daemon=True).start()
