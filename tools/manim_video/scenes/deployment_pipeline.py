"""Persian-first scene explaining the code-to-production release path."""

from __future__ import annotations

from manim import (
    BOLD,
    DOWN,
    LEFT,
    RIGHT,
    UP,
    Arrow,
    Circle,
    Create,
    Dot,
    FadeIn,
    FadeOut,
    GrowArrow,
    LaggedStart,
    Line,
    RoundedRectangle,
    Scene,
    Text,
    Transform,
    VGroup,
    VMobject,
    config,
)
import manimpango


BACKGROUND = "#07111A"
PANEL = "#10212D"
PANEL_LIGHT = "#183140"
EMERALD = "#39F5A2"
BLUE = "#6BAEFF"
MUTED = "#9CB1C0"
WHITE = "#F5FAFC"


def _choose_persian_font() -> str:
    """Prefer a Persian-capable installed font without bundling font files."""
    try:
        installed = {family.casefold() for family in manimpango.list_fonts()}
    except Exception:
        return ""

    for family in (
        "Vazirmatn",
        "Noto Sans Arabic",
        "Noto Naskh Arabic",
        "DejaVu Sans",
        "Arial",
    ):
        if family.casefold() in installed:
            return family
    return ""


PERSIAN_FONT = _choose_persian_font()
config.frame_width = 9
config.frame_height = 16
config.background_color = BACKGROUND


def _fa(text: str, size: int = 32, color: str = WHITE) -> Text:
    """Create Pango-shaped Persian text; the renderer supplies RTL shaping."""
    return Text(text, font=PERSIAN_FONT, font_size=size, color=color)


class DeploymentPipelineScene(Scene):
    """A short visual story: task, check, merge, production server, monitoring."""

    def construct(self) -> None:
        self.camera.background_color = BACKGROUND

        title = _fa("از کد تا نسخهٔ زنده", 42).move_to(UP * 6.2)
        subtitle = _fa("تست موفق، پایان کار نیست", 27, MUTED).next_to(title, DOWN, buff=0.35)
        self.play(FadeIn(title, shift=DOWN * 0.15), FadeIn(subtitle), run_time=0.7)
        self.wait(0.35)
        self.play(FadeOut(VGroup(title, subtitle)), run_time=0.4)

        # 1. Show the task text first. Keep this exact card on screen when it is checked.
        card = RoundedRectangle(
            width=7.0,
            height=4.2,
            corner_radius=0.28,
            stroke_color=EMERALD,
            stroke_width=4,
            fill_color=PANEL,
            fill_opacity=1,
        )
        card_header = _fa("وظیفهٔ فعلی", 31, MUTED).move_to(RIGHT * 0.55 + UP * 1.35)
        task = _fa("نوشتن کد", 43).move_to(DOWN * 0.05 + LEFT * 0.25)
        status = _fa("در حال انجام", 25, BLUE).move_to(DOWN * 1.05 + LEFT * 0.35)

        code_window = RoundedRectangle(
            width=1.15,
            height=0.78,
            corner_radius=0.12,
            stroke_color=BLUE,
            stroke_width=3,
            fill_color=PANEL_LIGHT,
            fill_opacity=1,
        ).move_to(LEFT * 2.35 + UP * 1.35)
        code_lines = VGroup(
            Line(LEFT * 0.34, RIGHT * 0.34, color=BLUE, stroke_width=3).move_to(LEFT * 2.35 + UP * 1.49),
            Line(LEFT * 0.24, RIGHT * 0.24, color=MUTED, stroke_width=3).move_to(LEFT * 2.35 + UP * 1.34),
            Line(LEFT * 0.28, RIGHT * 0.28, color=MUTED, stroke_width=3).move_to(LEFT * 2.35 + UP * 1.19),
        )

        self.play(
            Create(card),
            FadeIn(code_window),
            Create(code_lines),
            FadeIn(card_header),
            FadeIn(task, shift=UP * 0.12),
            FadeIn(status),
            run_time=0.9,
        )
        self.wait(0.7)

        check_circle = Circle(
            radius=0.34,
            stroke_color=EMERALD,
            stroke_width=5,
            fill_color=EMERALD,
            fill_opacity=0.12,
        ).move_to(RIGHT * 2.55 + DOWN * 0.05)
        check_mark = VMobject()
        check_mark.set_points_as_corners(
            [
                check_circle.get_center() + LEFT * 0.16 + DOWN * 0.01,
                check_circle.get_center() + LEFT * 0.025 + DOWN * 0.14,
                check_circle.get_center() + RIGHT * 0.19 + UP * 0.17,
            ]
        )
        check_mark.set_stroke(color=EMERALD, width=7)
        completed_status = _fa("انجام شد", 25, EMERALD).move_to(status.get_center())

        self.play(Create(check_circle), Create(check_mark), run_time=0.55)
        self.play(Transform(status, completed_status), run_time=0.4)
        self.wait(0.35)
        self.play(
            FadeOut(
                VGroup(
                    card,
                    card_header,
                    task,
                    status,
                    code_window,
                    code_lines,
                    check_circle,
                    check_mark,
                )
            ),
            run_time=0.45,
        )

        # 2. Make the merge concept explicit: two named branches join one main line.
        merge_title = _fa("ادغام تغییرات", 38).move_to(UP * 2.15)
        main_label = Text("main", font="DejaVu Sans", font_size=27, color=BLUE, weight=BOLD)
        feature_label = Text("feature", font="DejaVu Sans", font_size=27, color=EMERALD, weight=BOLD)
        main_label.move_to(LEFT * 2.15 + UP * 1.05)
        feature_label.move_to(LEFT * 2.0 + DOWN * 1.72)

        main_path = VMobject().set_points_as_corners(
            [
                LEFT * 3.0 + UP * 0.45,
                LEFT * 0.6 + UP * 0.45,
                RIGHT * 0.65 + UP * 0.45,
            ]
        )
        main_path.set_stroke(color=BLUE, width=8)
        feature_path = VMobject().set_points_as_corners(
            [
                LEFT * 3.0 + DOWN * 1.2,
                LEFT * 0.6 + DOWN * 1.2,
                RIGHT * 0.65 + UP * 0.45,
            ]
        )
        feature_path.set_stroke(color=EMERALD, width=8)
        main_node = Dot(LEFT * 3.0 + UP * 0.45, radius=0.13, color=BLUE)
        feature_node = Dot(LEFT * 3.0 + DOWN * 1.2, radius=0.13, color=EMERALD)
        merge_node = Dot(RIGHT * 0.65 + UP * 0.45, radius=0.2, color=EMERALD)
        output_arrow = Arrow(
            RIGHT * 0.85 + UP * 0.45,
            RIGHT * 2.8 + UP * 0.45,
            buff=0,
            color=EMERALD,
            stroke_width=7,
            max_tip_length_to_length_ratio=0.18,
        )

        self.play(FadeIn(merge_title), FadeIn(main_label), FadeIn(feature_label), run_time=0.45)
        self.play(
            Create(main_path),
            Create(feature_path),
            FadeIn(main_node),
            FadeIn(feature_node),
            run_time=1.0,
        )
        self.play(GrowArrow(output_arrow), FadeIn(merge_node), run_time=0.65)
        self.wait(0.4)
        self.play(
            FadeOut(
                VGroup(
                    merge_title,
                    main_label,
                    feature_label,
                    main_path,
                    feature_path,
                    main_node,
                    feature_node,
                    merge_node,
                    output_arrow,
                )
            ),
            run_time=0.4,
        )

        # 3. Show a recognizable server rack and light its production status.
        production_title = _fa("انتشار روی سرور", 38).move_to(UP * 3.05)
        production_label = Text(
            "PRODUCTION",
            font="DejaVu Sans",
            font_size=24,
            color=EMERALD,
            weight=BOLD,
        ).move_to(UP * 2.35)
        rack = RoundedRectangle(
            width=6.0,
            height=5.0,
            corner_radius=0.25,
            stroke_color=BLUE,
            stroke_width=4,
            fill_color=PANEL,
            fill_opacity=1,
        ).move_to(DOWN * 0.55)
        row_centers = [UP * 0.35, DOWN * 0.55, DOWN * 2.0]
        rack_rows = VGroup()
        status_leds = VGroup()
        for center in row_centers:
            row = RoundedRectangle(
                width=4.8,
                height=0.95,
                corner_radius=0.1,
                stroke_color=MUTED,
                stroke_width=2,
                fill_color=PANEL_LIGHT,
                fill_opacity=1,
            ).move_to(center)
            drive_lines = VGroup(
                Line(LEFT * 1.55, LEFT * 0.15, color=MUTED, stroke_width=3).move_to(center + UP * 0.15),
                Line(LEFT * 1.55, RIGHT * 0.15, color=MUTED, stroke_width=3).move_to(center + DOWN * 0.15),
            )
            led = Dot(center + RIGHT * 1.75, radius=0.13, color=MUTED)
            rack_rows.add(VGroup(row, drive_lines))
            status_leds.add(led)

        self.play(
            FadeIn(production_title),
            FadeIn(production_label),
            Create(rack),
            LaggedStart(*[Create(row) for row in rack_rows], lag_ratio=0.15),
            FadeIn(status_leds),
            run_time=1.0,
        )
        self.play(*[led.animate.set_color(EMERALD) for led in status_leds], run_time=0.65)
        self.wait(0.35)
        self.play(
            FadeOut(VGroup(production_title, production_label, rack, rack_rows, status_leds)),
            run_time=0.45,
        )

        # 4. A monitor with a clear heartbeat makes live health monitoring legible.
        monitor_title = _fa("پایش نسخهٔ زنده", 38).move_to(UP * 2.45)
        monitor = RoundedRectangle(
            width=6.6,
            height=3.9,
            corner_radius=0.2,
            stroke_color=BLUE,
            stroke_width=4,
            fill_color=PANEL,
            fill_opacity=1,
        ).move_to(UP * 0.05)
        grid = VGroup(
            Line(LEFT * 2.75, RIGHT * 2.75, color="#29404F", stroke_width=2).shift(UP * 0.75),
            Line(LEFT * 2.75, RIGHT * 2.75, color="#29404F", stroke_width=2).shift(DOWN * 0.55),
            Line(UP * 1.35, DOWN * 1.35, color="#29404F", stroke_width=2).shift(LEFT * 1.8),
            Line(UP * 1.35, DOWN * 1.35, color="#29404F", stroke_width=2).shift(RIGHT * 1.8),
        )
        heartbeat = VMobject().set_points_as_corners(
            [
                LEFT * 2.55 + DOWN * 0.1,
                LEFT * 1.5 + DOWN * 0.1,
                LEFT * 1.12 + UP * 0.2,
                LEFT * 0.82 + DOWN * 0.9,
                LEFT * 0.38 + UP * 1.05,
                RIGHT * 0.03 + DOWN * 0.1,
                RIGHT * 0.55 + DOWN * 0.1,
                RIGHT * 0.9 + UP * 0.35,
                RIGHT * 1.15 + DOWN * 0.1,
                RIGHT * 2.55 + DOWN * 0.1,
            ]
        ).set_stroke(color=EMERALD, width=8)
        heartbeat_label = _fa("سلامت سرویس بررسی می‌شود", 26, EMERALD).move_to(DOWN * 3.1)
        monitor_stand = VGroup(
            Line(DOWN * 1.92, DOWN * 2.35, color=BLUE, stroke_width=6),
            Line(LEFT * 1.05 + DOWN * 2.35, RIGHT * 1.05 + DOWN * 2.35, color=BLUE, stroke_width=7),
        )

        self.play(FadeIn(monitor_title), Create(monitor), FadeIn(grid), run_time=0.7)
        self.play(Create(heartbeat), FadeIn(monitor_stand), run_time=1.0)
        self.play(FadeIn(heartbeat_label), run_time=0.4)
        self.wait(0.55)
        self.play(
            FadeOut(
                VGroup(
                    monitor_title,
                    monitor,
                    grid,
                    heartbeat,
                    heartbeat_label,
                    monitor_stand,
                )
            ),
            run_time=0.45,
        )

        # Final takeaway, deliberately kept uncluttered.
        takeaway = _fa("تست موفق، انتشار واقعی نیست", 36).move_to(UP * 0.55)
        followup = _fa("نسخهٔ زنده را هم پایش کن", 30, EMERALD).next_to(
            takeaway,
            DOWN,
            buff=0.6,
        )
        underline = Line(LEFT * 2.7, RIGHT * 2.7, color=EMERALD, stroke_width=5).next_to(
            followup,
            DOWN,
            buff=0.55,
        )
        self.play(
            FadeIn(takeaway, shift=UP * 0.12),
            FadeIn(followup),
            Create(underline),
            run_time=0.8,
        )
        self.wait(1.0)
