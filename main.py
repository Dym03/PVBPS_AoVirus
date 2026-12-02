"""Vstupní bod a stavový automat pro Toboggan Jump (pygame remake)."""

from __future__ import annotations

import logging
import sys

import config
from game import GameState, TobogganGame
from workers import WorkerManager, create_default_manager


def _import_pygame():
    """Bezpečně naimportuje pygame a při absenci vypíše srozumitelnou hlášku."""
    try:
        import pygame  # type: ignore[import-not-found]
    except ModuleNotFoundError:
        print(
            "Chyba: knihovna 'pygame' není nainstalována.\n"
            "Nainstaluj závislosti projektu příkazem:\n"
            "    pip install -r requirements.txt\n"
            "nebo přímo:\n"
            "    pip install pygame",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    return pygame


def _handle_events(
    pygame_mod,
    game: TobogganGame,
    renderer,
    mouse_charging: bool,
) -> tuple[bool, bool]:
    """Zpracuje vstupní události podle aktuálního stavu stavového automatu.

    Args:
        pygame_mod: Naimportovaný modul ``pygame``.
        game: Instance ``TobogganGame``.
        renderer: Instance ``GameRenderer`` s mapou tlačítek.
        mouse_charging: Zda hráč aktuálně drží tlačítko myši pro nabíjení síly.

    Returns:
        Dvojice ``(pokračovat_ve_hře, mouse_charging)``.
    """
    for event in pygame_mod.event.get():
        if event.type == pygame_mod.QUIT:
            return False, False

        if event.type == pygame_mod.KEYDOWN:
            if event.key == pygame_mod.K_ESCAPE:
                if game.state == GameState.TITLE:
                    return False, False
                game.return_to_title()
                mouse_charging = False
                continue

            if game.state == GameState.TITLE and event.key in (
                pygame_mod.K_RETURN,
                pygame_mod.K_SPACE,
            ):
                game.start_new_game()
            elif game.state == GameState.ABOUT and event.key in (
                pygame_mod.K_RETURN,
                pygame_mod.K_SPACE,
            ):
                game.return_to_title()
            elif game.state == GameState.PLAY and event.key == pygame_mod.K_SPACE:
                game.begin_charge()
            elif game.state == GameState.SUCCESS and event.key in (
                pygame_mod.K_RETURN,
                pygame_mod.K_SPACE,
            ):
                game.advance_level()
            elif game.state == GameState.CRASH and event.key in (
                pygame_mod.K_RETURN,
                pygame_mod.K_SPACE,
            ):
                game.retry_level()
            elif game.state == GameState.WIN and event.key in (
                pygame_mod.K_RETURN,
                pygame_mod.K_SPACE,
            ):
                game.start_new_game()

        elif event.type == pygame_mod.KEYUP:
            if game.state == GameState.PLAY and event.key == pygame_mod.K_SPACE:
                game.release_charge()

        elif event.type == pygame_mod.MOUSEBUTTONDOWN and event.button == 1:
            hit = renderer.hit_test(event.pos)
            if game.state == GameState.TITLE:
                if hit == "start":
                    game.start_new_game()
                elif hit == "about":
                    game.open_about()
                elif hit == "quit":
                    return False, False
            elif game.state == GameState.ABOUT:
                if hit == "back":
                    game.return_to_title()
            elif game.state == GameState.PLAY:
                # Držení tlačítka GO nebo kliknutí kdekoli do herní scény nabíjí sílu
                game.begin_charge()
                mouse_charging = True
            elif game.state == GameState.SUCCESS:
                if hit == "next":
                    game.advance_level()
            elif game.state == GameState.CRASH:
                if hit == "retry":
                    game.retry_level()
            elif game.state == GameState.WIN:
                if hit == "play_again":
                    game.start_new_game()
                elif hit == "menu":
                    game.return_to_title()

        elif event.type == pygame_mod.MOUSEBUTTONUP and event.button == 1:
            if mouse_charging and game.state == GameState.PLAY:
                game.release_charge()
            mouse_charging = False

    return True, mouse_charging


def _poll_worker_safely(manager: WorkerManager, logger: logging.Logger) -> None:
    """Neblokujícím způsobem odbaví frontu workeru bez rizika pádu game loopu."""
    try:
        results = manager.poll_results()
        for item in results:
            if item.error:
                logger.warning("Worker '%s' nahlásil chybu: %s", item.worker_name, item.error)
            else:
                logger.debug(
                    "Worker '%s' tick=%s score=%s",
                    item.worker_name,
                    item.payload.get("tick"),
                    item.score,
                )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Chyba při čtení výsledků z worker fronty: %s", exc)


def main() -> int:
    """Spustí aplikaci Toboggan Jump včetně background worker vrstvy.

    Returns:
        Návratový kód procesu (``0`` při korektním ukončení).
    """
    logger = config.setup_logging()
    pygame_mod = _import_pygame()

    # Import rendereru až po ověření dostupnosti pygame
    from render import GameRenderer, SoundEffects

    logger.info(
        "Spouštím %s (USE_REAL_WORKER=%s).",
        config.WINDOW_TITLE,
        config.USE_REAL_WORKER,
    )

    worker_manager = create_default_manager()
    worker_manager.start_all()

    pygame_mod.init()
    try:
        screen = pygame_mod.display.set_mode((config.SCREEN_WIDTH, config.SCREEN_HEIGHT))
        pygame_mod.display.set_caption(config.WINDOW_TITLE)
        clock = pygame_mod.time.Clock()

        game = TobogganGame()
        renderer = GameRenderer(screen)
        sounds = SoundEffects(enabled=config.ENABLE_AUDIO)

        running = True
        mouse_charging = False

        while running:
            dt = clock.tick(config.FPS) / 1000.0
            running, mouse_charging = _handle_events(pygame_mod, game, renderer, mouse_charging)
            if not running:
                break

            game.update(dt)
            for sound_name in game.pop_sounds():
                sounds.play(sound_name)

            _poll_worker_safely(worker_manager, logger)

            renderer.render(
                game,
                worker_status_text=worker_manager.status_text(),
                worker_running=worker_manager.is_any_running(),
            )
            pygame_mod.display.flip()

    except KeyboardInterrupt:
        logger.info("Aplikace přerušena signálem KeyboardInterrupt.")
    finally:
        logger.info("Ukončuji background workery a zavírám okno.")
        worker_manager.stop_all()
        pygame_mod.quit()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
