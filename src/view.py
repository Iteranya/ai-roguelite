"""Terminal view — printing and prompts only, no game rules."""

from models import Campaign, Event, Stat


def show_banner(campaign: Campaign) -> None:
    print("=" * 60)
    print(f"CAMPAIGN: {campaign.name}")
    if campaign.desc:
        print(campaign.desc)
    if campaign.persona:
        p = campaign.persona
        print(f"\n{p.name}")
        if p.goal:
            print(f"Goal: {p.goal}")
        if p.flaw:
            print(f"Flaw: {p.flaw}")
    print("=" * 60)


def show_status(turn: int, total_turns: int, energy: int, mood: str,
                stats: list[tuple[Stat, str]], next_gate: str = "") -> None:
    print(f"\n--- Turn {turn}/{total_turns} | Energy {energy}/100 | Mood {mood} ---")
    for stat, value in stats:
        icon = f"{stat.stat_icon_png} " if stat.stat_icon_png else ""
        print(f"  {icon}{stat.name}: {value}")
    if next_gate:
        print(f"  {next_gate}")


def show_event(event: Event) -> None:
    print(f"\n>> {event.name}")
    if event.desc:
        print(event.desc)
    for beat in event.story or []:
        print(f"   {beat}")


def show_lines(lines: list[str]) -> None:
    for line in lines:
        print(line)


def ask_action(stats: list[Stat]) -> str:
    """Prompt until a valid action is entered. Returns 'train:<id>' | 'rest' | 'recreate' | 'quit'."""
    print("\nChoose an action:")
    for i, stat in enumerate(stats, 1):
        icon = f"{stat.stat_icon_png} " if stat.stat_icon_png else ""
        facility = f" @ {stat.facility_name}" if stat.facility_name else ""
        print(f"  {i}. Train {icon}{stat.name}{facility}")
    print(f"  {len(stats) + 1}. Rest (+40 energy)")
    print(f"  {len(stats) + 2}. Recreation (+15 energy, +1 mood)")
    print("  0. Quit")

    while True:
        try:
            choice = input("> ").strip()
        except EOFError:
            return "quit"

        if choice == "0":
            return "quit"
        if choice.isdigit():
            n = int(choice)
            if 1 <= n <= len(stats):
                return f"train:{stats[n - 1].id}"
            if n == len(stats) + 1:
                return "rest"
            if n == len(stats) + 2:
                return "recreate"
        print("Invalid choice — try again.")


def show_game_over(lines: list[str]) -> None:
    print("\n" + "=" * 60)
    print("GAME OVER")
    for line in lines:
        print(line)
    print("=" * 60)


def show_win(lines: list[str]) -> None:
    print("\n" + "=" * 60)
    print("CAMPAIGN COMPLETE")
    for line in lines:
        print(line)
    print("=" * 60)
