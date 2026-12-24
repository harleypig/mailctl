"""The helpers in ``conftest.py`` the other tests stand on."""

from conftest import settle
from textual.app import App
from textual.widgets import Button


# ----------------------------------------------------------------------------
async def test_what_a_wait_saw_has_its_place_once_it_ends():
    """A widget put up as the wait ends can be clicked, or reached by Tab,
    straight after it (#705). Break: have ``settle`` return without drawing
    the screen, and the button has no place yet."""
    app: App[None] = App()

    async with app.run_test() as pilot:

        def put_up() -> bool:
            app.screen.mount(Button("Press"))

            return True

        await settle(pilot, put_up)

        assert app.screen.query_one(Button).region
