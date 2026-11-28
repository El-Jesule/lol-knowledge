"""Combat minor runes evaluated during rotations (lol-knowledge/mechanics/runes.md).

Pure functions and stateful rotation helper over already-loaded rune data.
Covers the eight combat minor runes of phase 39: Coup de Grace, Cut Down,
Last Stand, Axiom Arcanist (NullifyingOrb), Scorch, Cheap Shot, Sudden Impact
and Demolish.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction

from .damage import DamageType, format_number
from .errors import RotationError, StatsError
from .resources import ResourceEvent
from .rune_keystones import (
    DelayedRuneProc,
    KeystoneCombat,
    RuneModifier,
    RuneProc,
    RuneStatBonus,
    require_target_kind,
    rune_source,
)
from .runes import (
    COMBAT_MINOR_RUNE_KEYS,
    RULES,
    Rune,
    RuneData,
    adaptive_stat,
    fraction_input,
    int_input,
    linear_by_level,
    rune_level_bounds,
    rune_level_table,
    rune_value,
)
from .scenario import Target
from .stats import Label, StatBlocked, StatSheet, champion_resource, weakest
from .survival import HealEvent, absorb_life_heal

_require_target_kind = require_target_kind
_rune_source = rune_source


class RuneCombat:
    """Combat minor rune state for one rotation."""

    def __init__(
        self,
        rune_ids: Sequence[int],
        data: RuneData | None,
        sheet: StatSheet,
        target: Target,
        *,
        has_ultimate_step: bool,
        holder_range: str | None,
        inputs: Mapping[str, Fraction],
        timeline: bool,
        ap_weight: Fraction | None = None,
    ) -> None:
        self.data = data
        self.sheet = sheet
        self.target = target
        self.holder_range = holder_range
        self.timeline = timeline
        self.ap_weight = ap_weight
        self.notes: list[str] = []
        self.weakened = False
        self._keystones = KeystoneCombat(
            rune_ids,
            data,
            sheet,
            target,
            holder_range=holder_range,
            inputs=inputs,
            timeline=timeline,
            ap_weight=ap_weight,
        )
        self.notes.extend(self._keystones.notes)
        self.weakened |= self._keystones.weakened
        self._reported_keystone_notes = len(self._keystones.notes)

        self._coup: tuple[Rune, Fraction, Fraction] | None = None
        self._cut_down: tuple[Rune, Fraction, Fraction] | None = None
        self._last_stand: RuneModifier | None = None
        self._axiom: RuneModifier | None = None
        self._scorch: Rune | None = None
        self._cheap_shot: Rune | None = None
        self._sudden_impact: Rune | None = None
        self._demolish: Rune | None = None
        self._revitalize: Rune | None = None
        self._shield_bash: Rune | None = None
        self._shield_bash_amount = Fraction(0)
        self._taste_of_blood: Rune | None = None
        self._absorb_life: Rune | None = None
        self._triumph: Rune | None = None
        self._font_of_life: Rune | None = None
        self._presence_of_mind: Rune | None = None
        self._manaflow_band: Rune | None = None
        self._time_warp_tonic: Rune | None = None
        self.item_haste = Fraction(0)

        self._fired: set[int] = set()
        self._ready: dict[int, Fraction] = {}
        self._demolish_hits = 0
        self._delayed: list[DelayedRuneProc] = []
        self._has_stat_bonuses = False
        self._has_dealt_modifiers = False

        if not rune_ids or data is None:
            return
        self._has_stat_bonuses = True
        self._has_dealt_modifiers = True
        self._base = Label.DERIVED if data.matches_patch(sheet.champion.patch) else Label.PENDING
        seen: set[int] = set()
        for rune_id in rune_ids:
            if rune_id in seen:
                continue
            seen.add(rune_id)
            rune = data.runes.get(rune_id)
            if rune is None:
                continue
            if rune.key == "ManaflowBand":
                self._manaflow_band = rune
                continue
            if rune.key == "CosmicInsight":
                self.item_haste += rune_value(rune, "ItemHaste")
                continue
            if rune.key == "TimeWarpTonic":
                self._time_warp_tonic = rune
                continue
            if rune.key not in COMBAT_MINOR_RUNE_KEYS:
                continue
            try:
                self._configure(rune, inputs, has_ultimate_step)
            except StatsError as exc:
                raise RotationError(str(exc)) from exc

    def _configure(
        self, rune: Rune, inputs: Mapping[str, Fraction], has_ultimate_step: bool
    ) -> None:
        assert self.data is not None
        if rune.key == "CoupDeGrace":
            if _require_target_kind(rune, self.target) != "champion":
                return
            self._coup = (
                rune,
                rune_value(rune, "BonusPercentDamage") * 100,
                rune_value(rune, "EnemyHealthPercentageThreshold"),
            )
            return

        if rune.key == "CutDown":
            if _require_target_kind(rune, self.target) != "champion":
                return
            self._cut_down = (
                rune,
                rune_value(rune, "BonusPercentDamage") * 100,
                rune_value(rune, "EnemyHealthPercentageThreshold"),
            )
            return

        if rune.key == "LastStand":
            if self.target.kind not in (None, "champion"):
                return
            hp_pct = fraction_input(inputs, "attacker_health_percent")
            if hp_pct is None:
                self.notes.append(
                    f"rune {rune.id} {rune.name}: needs --input attacker_health_percent=<0..1> "
                    f"({RULES})"
                )
                self.weakened = True
                return
            start = rune_value(rune, "HealthThresholdStart")
            end = rune_value(rune, "HealthThresholdEnd")
            if hp_pct > start:
                pct_text = format_number(start * 100)
                self.notes.append(
                    f"rune {rune.id} {rune.name}: inactive above {pct_text}% attacker health"
                )
                return
            _require_target_kind(rune, self.target)
            low = rune_value(rune, "MinBonusDamagePercent") * 100
            high = rune_value(rune, "MaxBonusDamagePercent") * 100
            label = self._base
            note = f"scenario: attacker_health_percent={format_number(hp_pct)}"
            if hp_pct <= end:
                percent = high
            elif hp_pct == start:
                percent = low
                label = Label.PENDING
                note += "; at exact 60% threshold (< vs <= not measured)"
            else:
                percent = low + (high - low) * (start - hp_pct) / (start - end)
            self._last_stand = RuneModifier(f"rune:{rune.id} {rune.key}", percent, label, note)
            return

        if rune.key == "NullifyingOrb":
            self.notes.append(
                f"rune {rune.id} {rune.name}: ultimate heal/shield amp and takedown cooldown "
                "refund are not modelled"
            )
            if not has_ultimate_step:
                self.notes.append(f"rune {rune.id} {rune.name}: no R step in rotation")
                return
            aoe = int_input(inputs, "ultimate_aoe", minimum=0, maximum=1)
            if aoe is None:
                self.notes.append(
                    f"rune {rune.id} {rune.name}: needs --input ultimate_aoe=0|1 "
                    "(12% single-target, 8% AoE)"
                )
                self.weakened = True
                return
            key = "AOEAmp" if aoe == 1 else "DamageAmp"
            mode = "AoE" if aoe == 1 else "single-target"
            self._axiom = RuneModifier(
                f"rune:{rune.id} {rune.key}",
                rune_value(rune, key) * 100,
                self._base,
                f"scenario: ultimate_aoe={aoe} ({mode})",
            )
            return

        if rune.key == "Scorch":
            if _require_target_kind(rune, self.target) != "champion":
                return
            self._scorch = rune
            return

        if rune.key == "CheapShot":
            if self.target.kind not in (None, "champion"):
                return
            impaired = int_input(inputs, "target_impaired", minimum=0, maximum=1)
            if impaired is None:
                self.notes.append(
                    f"rune {rune.id} {rune.name}: needs --input target_impaired=0|1 ({RULES})"
                )
                self.weakened = True
                return
            if impaired == 0:
                self.notes.append(f"rune {rune.id} {rune.name}: inactive (target_impaired=0)")
                return
            _require_target_kind(rune, self.target)
            self._cheap_shot = rune
            return

        if rune.key == "SuddenImpact":
            if self.target.kind not in (None, "champion"):
                return
            armed = int_input(inputs, "sudden_impact", minimum=0, maximum=1)
            if armed is None:
                self.notes.append(
                    f"rune {rune.id} {rune.name}: needs --input sudden_impact=0|1 ({RULES})"
                )
                self.weakened = True
                return
            if armed == 0:
                self.notes.append(f"rune {rune.id} {rune.name}: inactive (sudden_impact=0)")
                return
            _require_target_kind(rune, self.target)
            self._sudden_impact = rune
            return

        if rune.key == "Demolish":
            if _require_target_kind(rune, self.target) != "structure":
                return
            if self.holder_range is None:
                raise RotationError(
                    f"rune {rune.id} {rune.name}: needs --attacker-range melee|ranged"
                )
            self._demolish = rune
            return

        if rune.key == "Revitalize":
            self._revitalize = rune
            return

        if rune.key == "ShieldBash":
            if self.target.kind not in (None, "champion"):
                return
            _require_target_kind(rune, self.target)
            if "shield_amount" in inputs:
                amt = inputs["shield_amount"]
                if amt < 0:
                    raise RotationError(
                        f"input shield_amount: must not be negative, got {format_number(amt)}"
                    )
                self._shield_bash_amount = amt
            self._shield_bash = rune
            return

        if rune.key == "TasteOfBlood":
            if _require_target_kind(rune, self.target) != "champion":
                return
            self._taste_of_blood = rune
            return

        if rune.key == "AbsorbLife":
            if _require_target_kind(rune, self.target) == "structure":
                return
            self._absorb_life = rune
            return

        if rune.key == "Triumph":
            if _require_target_kind(rune, self.target) != "champion":
                return
            self._triumph = rune
            self.notes.append(f"rune {rune.id} {rune.name}: bonus gold is not modelled")
            return

        if rune.key == "FontOfLife":
            if self.target.kind not in (None, "champion"):
                return
            impaired = int_input(inputs, "target_impaired", minimum=0, maximum=1)
            if impaired is None:
                self.notes.append(
                    f"rune {rune.id} {rune.name}: needs --input target_impaired=0|1 ({RULES})"
                )
                self.weakened = True
                return
            if impaired == 0:
                self.notes.append(f"rune {rune.id} {rune.name}: inactive (target_impaired=0)")
                return
            _require_target_kind(rune, self.target)
            if self.holder_range is None:
                raise RotationError(
                    f"rune {rune.id} {rune.name}: needs --attacker-range melee|ranged"
                )
            self._font_of_life = rune
            return

        if rune.key == "PresenceOfMind":
            pool = champion_resource(self.sheet)
            if pool.kind not in {"mana", "energy"}:
                self.notes.append(
                    f"rune {rune.id} {rune.name}: champion uses {pool.name!r} (replaced by "
                    "Triumph in-game; no resource restored)"
                )
                return
            if _require_target_kind(rune, self.target) != "champion":
                return
            if pool.kind == "mana" and self.holder_range is None:
                raise RotationError(
                    f"rune {rune.id} {rune.name}: needs --attacker-range melee|ranged"
                )
            self._presence_of_mind = rune

    def dealt_modifiers(
        self, part_kind: str, slot: str | None, target_stats: Mapping[str, Fraction]
    ) -> list[RuneModifier]:
        """Damage-dealt percentage modifiers applicable to one part."""
        result: list[RuneModifier] = []
        current = target_stats["current_health"]
        maximum = target_stats["max_health"]
        if self._coup is not None:
            rune, percent, threshold = self._coup
            if current < threshold * maximum:
                result.append(RuneModifier(f"rune:{rune.id} {rune.key}", percent, self._base))
        if self._cut_down is not None:
            rune, percent, threshold = self._cut_down
            if current > threshold * maximum:
                result.append(RuneModifier(f"rune:{rune.id} {rune.key}", percent, self._base))
        if self._last_stand is not None:
            result.append(self._last_stand)
        if self._axiom is not None and part_kind == "ability" and slot == "R":
            result.append(self._axiom)
        result.extend(self._keystones.dealt_modifiers())
        return result

    @property
    def speed_changed(self) -> bool:
        return self._keystones.speed_changed

    def active_stat_bonuses(self, at: Fraction, base_sheet: StatSheet) -> list[RuneStatBonus]:
        return self._keystones.active_stat_bonuses(at, base_sheet)

    def healing_rate(self) -> tuple[Fraction, Label, str] | None:
        return self._keystones.healing_rate()

    def drain_runtime_updates(self) -> tuple[list[str], bool]:
        """New notes or weakening produced by keystones during rotation steps."""
        new_notes = self._keystones.notes[self._reported_keystone_notes :]
        self._reported_keystone_notes = len(self._keystones.notes)
        return new_notes, self._keystones.weakened

    def _can_fire(self, rune: Rune, clock: Fraction) -> bool:
        if not self.timeline:
            return rune.id not in self._fired
        return clock >= self._ready.get(rune.id, Fraction(0))

    def _mark_fired(self, rune: Rune, clock: Fraction, cooldown: Fraction) -> bool:
        """Record activation; return True when this is a repeat activation in timeline."""
        repeated = rune.id in self._fired
        self._fired.add(rune.id)
        if self.timeline:
            self._ready[rune.id] = clock + cooldown
        return repeated

    def on_step(
        self, slot: str | None, dealt_damage: bool, clock: Fraction, sheet: StatSheet
    ) -> list[RuneProc]:
        """Immediate rune procs for one attack or ability step (and schedule delayed procs)."""
        assert self.data is not None or not (
            self._cheap_shot or self._sudden_impact or self._scorch or self._demolish
        )
        procs: list[RuneProc] = []
        level = sheet.level

        if (
            self._cheap_shot is not None
            and dealt_damage
            and self._can_fire(self._cheap_shot, clock)
        ):
            rune = self._cheap_shot
            assert self.data is not None
            raw = linear_by_level(
                rune_value(rune, "DamageIncMin"), rune_value(rune, "DamageIncMax"), level
            )
            self._mark_fired(rune, clock, rune_value(rune, "Cooldown"))
            procs.append(
                RuneProc(
                    f"{_rune_source(rune, self.data)} ({rune.name})",
                    DamageType.TRUE,
                    raw,
                    self._base,
                    ("scenario: target_impaired=1",),
                )
            )

        if (
            self._sudden_impact is not None
            and dealt_damage
            and self._can_fire(self._sudden_impact, clock)
        ):
            rune = self._sudden_impact
            assert self.data is not None
            raw = linear_by_level(
                rune_value(rune, "MinDamageTooltip"), rune_value(rune, "MaxDamageTooltip"), level
            )
            repeated = self._mark_fired(rune, clock, rune_value(rune, "Cooldown"))
            notes = ["scenario: sudden_impact=1"]
            if repeated:
                notes.append("assumes armed again after cooldown")
            procs.append(
                RuneProc(
                    f"{_rune_source(rune, self.data)} ({rune.name})",
                    DamageType.TRUE,
                    raw,
                    self._base,
                    tuple(notes),
                )
            )

        if (
            self._scorch is not None
            and slot is not None
            and dealt_damage
            and self._can_fire(self._scorch, clock)
        ):
            rune = self._scorch
            assert self.data is not None
            raw = linear_by_level(rune_value(rune, "damage"), rune_value(rune, "damagemax"), level)
            delay = rune_value(rune, "dotduration")
            cooldown = rune_value(rune, "BurnlockoutDuration")
            self._mark_fired(rune, clock, cooldown)
            if self.timeline:
                at = clock + delay
                src = f"{_rune_source(rune, self.data)} ({rune.name}) at {format_number(at)} s"
                self._delayed.append(
                    DelayedRuneProc(at, RuneProc(src, DamageType.MAGIC, raw, self._base))
                )
            else:
                procs.append(
                    RuneProc(
                        f"{_rune_source(rune, self.data)} ({rune.name})",
                        DamageType.MAGIC,
                        raw,
                        self._base,
                        (
                            f"fires once without --timeline ({format_number(delay)} s delay and "
                            f"{format_number(cooldown)} s cooldown apply with --timeline)",
                        ),
                    )
                )

        if self._demolish is not None and slot is None:
            rune = self._demolish
            assert self.data is not None
            if not self.timeline or clock >= self._ready.get(rune.id, Fraction(0)):
                required = int(rune_value(rune, "{97664ba4}"))
                self._demolish_hits += 1
                if self._demolish_hits >= required:
                    self._demolish_hits = 0
                    self._mark_fired(rune, clock, rune_value(rune, "CooldownSeconds"))
                    health = sheet["health"]
                    try:
                        max_hp = health.total()
                    except StatBlocked as exc:
                        raise RotationError(f"rune {rune.id} {rune.name}: {exc}") from exc
                    if self.holder_range == "melee":
                        base_dmg = rune_value(rune, "BaseDamageMelee")
                        ratio = rune_value(rune, "HPRatioMelee")
                    else:
                        base_dmg = rune_value(rune, "BaseDamageRanged")
                        ratio = rune_value(rune, "HPRatioRanged")
                    demolish_notes: tuple[str, ...] = ()
                    if not self.timeline:
                        cd = format_number(rune_value(rune, "CooldownSeconds"))
                        demolish_notes = (f"without --timeline, ignores its {cd} s cooldown",)
                    procs.append(
                        RuneProc(
                            f"{_rune_source(rune, self.data)} ({rune.name})",
                            DamageType.PHYSICAL,
                            base_dmg + ratio * max_hp,
                            weakest((self._base, health.label)),
                            demolish_notes,
                        )
                    )

        if self._shield_bash is not None and slot is None and self._shield_bash_amount > 0:
            rune = self._shield_bash
            assert self.data is not None
            shield_amt = self._shield_bash_amount
            self._shield_bash_amount = Fraction(0)
            try:
                bonus_hp = sheet["health"].scoped("bonus")
                bonus_ad = sheet["attack_damage"].scoped("bonus")
                ap = sheet["ability_power"].total()
            except StatBlocked as exc:
                raise RotationError(f"rune {rune.id} {rune.name}: {exc}") from exc
            stat_name, ad_label, ad_note = adaptive_stat(bonus_ad, ap, self.ap_weight)
            dtype = DamageType.MAGIC if stat_name == "ability_power" else DamageType.PHYSICAL
            raw = (
                linear_by_level(
                    rune_value(rune, "ProcBaseMin"), rune_value(rune, "ProcBaseMax"), level
                )
                + bonus_hp * rune_value(rune, "BonusHealthRatio") / 100
                + shield_amt * rune_value(rune, "ShieldRatio") / 100
            )
            sb_notes = [f"shield amount {format_number(shield_amt)}"]
            if ad_note:
                sb_notes.append(ad_note)
            procs.append(
                RuneProc(
                    f"{_rune_source(rune, self.data)} ({rune.name})",
                    dtype,
                    raw,
                    weakest((self._base, sheet["health"].label, ad_label)),
                    tuple(sb_notes),
                )
            )

        procs.extend(self._keystones.on_step(slot, dealt_damage, clock, sheet))
        return procs

    def on_step_complete(
        self,
        step_damage: Fraction,
        clock: Fraction,
        sheet: StatSheet,
        health_before: Fraction,
        health_after: Fraction,
        max_health: Fraction,
    ) -> list[RuneProc]:
        return self._keystones.on_step_complete(
            step_damage, clock, sheet, health_before, health_after, max_health
        )

    def has_active_burn(self) -> bool:
        return self._keystones.has_active_burn()

    def burn_split_times(self, start: Fraction, until: Fraction) -> list[Fraction]:
        return self._keystones.burn_split_times(start, until)

    def accrue_burn(self, begin: Fraction, finish: Fraction) -> RuneProc | None:
        return self._keystones.accrue_burn(begin, finish)

    def clear_expired_burns(self, until: Fraction) -> None:
        self._keystones.clear_expired_burns(until)

    def time_warp_ratio(self) -> Fraction:
        """Upfront potion restoration fraction from 8352 Time Warp Tonic (0.40 or 0)."""
        if self._time_warp_tonic is None:
            return Fraction(0)
        return rune_value(self._time_warp_tonic, "RestorationPercentage")

    def has_due_procs(self, until: Fraction) -> bool:
        return any(item.at <= until for item in self._delayed) or self._keystones.has_due_procs(
            until
        )

    def due_times(self, until: Fraction) -> list[Fraction]:
        return [
            *(item.at for item in self._delayed if item.at <= until),
            *self._keystones.due_times(until),
        ]

    def pop_due(self, at: Fraction) -> list[RuneProc]:
        due = [item.proc for item in self._delayed if item.at <= at]
        if due:
            self._delayed = [item for item in self._delayed if item.at > at]
        due.extend(self._keystones.pop_due(at))
        return due

    def last_pending_time(self) -> Fraction | None:
        times = [item.at for item in self._delayed]
        burn_end = self._keystones.burn_end()
        if burn_end is not None:
            times.append(burn_end)
        ks_delayed = self._keystones.last_delayed_time()
        if ks_delayed is not None:
            times.append(ks_delayed)
        return max(times) if times else None

    def revitalize_low_hp_amp(self, attacker_hp_fraction: Fraction) -> Fraction:
        """Extra +10% healing/shielding from Revitalize below 40% attacker HP."""
        if self._revitalize is None:
            return Fraction(0)
        cutoff = rune_value(self._revitalize, "HealthCutoff") / 100
        if attacker_hp_fraction < cutoff:
            return rune_value(self._revitalize, "ExtraAmp") / 100
        return Fraction(0)

    def on_attacker_shield(self, amount: Fraction, clock: Fraction) -> None:
        """Notify runes (Shield Bash) that the attacker gained a shield."""
        if self._shield_bash is not None and amount > 0:
            self._shield_bash_amount = max(self._shield_bash_amount, amount)

    def on_step_heals(
        self,
        slot: str | None,
        dealt_damage: bool,
        killed_target: bool,
        clock: Fraction,
        sheet: StatSheet,
        attacker_hp: Fraction | None,
        attacker_max_hp: Fraction | None,
    ) -> list[HealEvent]:
        """Direct rune heal events triggered by a step."""
        heals: list[HealEvent] = self._keystones.pop_step_heals()
        if self.data is None:
            return heals
        level = sheet.level

        if (
            self._taste_of_blood is not None
            and dealt_damage
            and self._can_fire(self._taste_of_blood, clock)
        ):
            rune = self._taste_of_blood
            full_hp = (
                attacker_hp is not None
                and attacker_max_hp is not None
                and attacker_hp >= attacker_max_hp
            )
            if not full_hp:
                try:
                    bonus_ad = sheet["attack_damage"].scoped("bonus")
                    ap = sheet["ability_power"].total()
                except StatBlocked as exc:
                    raise RotationError(f"rune {rune.id} {rune.name}: {exc}") from exc
                self._mark_fired(rune, clock, rune_value(rune, "Cooldown"))
                raw = (
                    linear_by_level(
                        rune_value(rune, "HealAmount"), rune_value(rune, "HealAmountMax"), level
                    )
                    + bonus_ad * rune_value(rune, "ADRatio")
                    + ap * rune_value(rune, "APRatio")
                )
                heals.append(
                    HealEvent(
                        f"{_rune_source(rune, self.data)} ({rune.name})",
                        raw,
                        raw,
                        True,
                        False,
                        weakest(
                            (self._base, sheet["attack_damage"].label, sheet["ability_power"].label)
                        ),
                    )
                )

        if (
            self._font_of_life is not None
            and dealt_damage
            and self._can_fire(self._font_of_life, clock)
        ):
            rune = self._font_of_life
            self._mark_fired(rune, clock, rune_value(rune, "Cooldown"))
            low, high = rune_level_bounds(rune, "BaseHeal")
            raw = linear_by_level(low, high, level)
            if self.holder_range == "ranged":
                raw *= rune_value(rune, "RangedMod")
            heals.append(
                HealEvent(
                    f"{_rune_source(rune, self.data)} ({rune.name})",
                    raw,
                    raw,
                    True,
                    False,
                    self._base,
                    ("scenario: target_impaired=1", f"font of life ({self.holder_range})"),
                )
            )

        if self._absorb_life is not None and killed_target:
            rune = self._absorb_life
            raw = absorb_life_heal(level)
            heals.append(
                HealEvent(
                    f"{_rune_source(rune, self.data)} ({rune.name})",
                    raw,
                    raw,
                    True,
                    False,
                    self._base,
                    ("on kill",),
                )
            )

        if self._triumph is not None and killed_target:
            rune = self._triumph
            try:
                max_hp = sheet["health"].total()
            except StatBlocked as exc:
                raise RotationError(f"rune {rune.id} {rune.name}: {exc}") from exc
            missing_hp = (
                max(Fraction(0), attacker_max_hp - attacker_hp)
                if (attacker_hp is not None and attacker_max_hp is not None)
                else Fraction(0)
            )
            raw = max_hp * rune_value(rune, "TriumphMaxHealthRestored") + missing_hp * rune_value(
                rune, "MissingHealthRestored"
            )
            t_notes = ["on champion takedown"]
            if attacker_hp is None:
                t_notes.append("missing health taken as 0 without attacker_health_percent")
            heals.append(
                HealEvent(
                    f"{_rune_source(rune, self.data)} ({rune.name})",
                    raw,
                    raw,
                    True,
                    False,
                    weakest((self._base, sheet["health"].label)),
                    tuple(t_notes),
                )
            )

        return heals

    def manaflow_band_config(
        self, sheet: StatSheet
    ) -> tuple[Fraction, Fraction, Label, str] | None:
        """Missing-mana regen config ``(fraction, interval_s, label, source)`` for Manaflow Band."""
        if self._manaflow_band is None or self.data is None:
            return None
        pool = champion_resource(sheet)
        if pool.kind != "mana":
            return None
        rune = self._manaflow_band
        return (
            rune_value(rune, "PercentManaRestore"),
            rune_value(rune, "PercentManaRestoreCooldown"),
            self._base,
            f"{_rune_source(rune, self.data)} ({rune.name})",
        )

    def on_step_resource_restores(
        self,
        dealt_damage: bool,
        killed_target: bool,
        clock: Fraction,
        sheet: StatSheet,
        resource_kind: str,
        max_resource: Fraction,
    ) -> list[ResourceEvent]:
        """Resource restore events triggered by combat runes (Presence of Mind)."""
        if self._presence_of_mind is None or self.data is None:
            return []
        if resource_kind not in {"mana", "energy"}:
            return []
        rune = self._presence_of_mind
        source = f"{_rune_source(rune, self.data)} ({rune.name})"
        events: list[ResourceEvent] = []

        if dealt_damage and self._can_fire(rune, clock):
            cd = rune_value(rune, "CooldownDuration")
            self._mark_fired(rune, clock, cd)
            notes: list[str] = []
            if resource_kind == "mana":
                melee = rune_level_table(rune, "{47582016}", sheet.level)
                raw = melee * Fraction(4, 5) if self.holder_range == "ranged" else melee
                notes.append(f"damaging champion ({self.holder_range})")
            else:
                raw = rune_value(rune, "EnergyRestore")
                notes.append("damaging champion (energy)")
            if not self.timeline:
                notes.append(
                    f"fires once without --timeline ({format_number(cd)} s cooldown applies "
                    "with --timeline)"
                )
            events.append(
                ResourceEvent(source, resource_kind, "restore", raw, raw, self._base, tuple(notes))
            )

        if killed_target and max_resource > 0:
            pct = rune_value(rune, "PercentManaRestore")
            raw = max_resource * pct
            events.append(
                ResourceEvent(
                    f"{source} takedown",
                    resource_kind,
                    "restore",
                    raw,
                    raw,
                    self._base,
                    (
                        f"on champion takedown ({format_number(pct * 100)}% max {resource_kind}; "
                        "1 s in-game delay applied on lethal step)",
                    ),
                )
            )

        return events
