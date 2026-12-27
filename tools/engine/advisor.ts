/**
 * Which build to go for, worked out with the battle engine of https://github.com/1vcian/fm (MIT).
 *
 * A build is measured by its strength: how far the damage, health and skills of the whole account can
 * be scaled down until it wins half of the same seeded main quest battles. That is one number for
 * damage and survival together, and it does not depend on where exactly the account gets stuck.
 *
 * ``duel`` is something else: the challenges of the league, one player against another.
 *
 * tools/build_engine.py bundles this file for forge_master/game/advisor.py, which explains the rest.
 */
import config from 'virtual:config';
import { mainBattleWins } from '@fm/utils/BattleSimulator';
import { QuestMeter, questBattleLabel, questLine } from '@fm/presets/mainProgress';
import { setGameTiers } from '@fm/utils/gameTiers';
import { PvpBattle, pvpConfigFromJson } from '@fm/pvp/simulate';
import { playerUnitSpec, skillSpecs } from '@fm/engine';
import { runSeed } from '@fm/engine/rng';

type Stats = Record<string, number>;
interface Roll { piece: string; stat: string; value: number; fixed: boolean; }
interface Skill { id: string; damage: number; health: number; }
interface Account {
    damage: number; health: number; stats: Stats; ranged: boolean; weapon: string | null; weaponDamage: number;
    skills: Skill[]; moveSpeed: number; nthAttack: number; mount: string | null;
    rolls: Roll[]; most: Stats; quality: number;
}
/** Stat id -> how many of the forged rolls have it. */
type Counts = Record<string, number>;
interface Step { piece: string; from: string; to: string; value: number; strength: number; }

const { weapons, mounts, meleeBase, ...files } = config as any;
setGameTiers(files.gameTiers);
const libs: any = files;
const line = questLine(libs);
const STAGES = [-2, 4, 10];
/** Battles per measurement and how finely the scale is halved: to rank ideas, and to compare builds. */
const ROUGH = { runs: 12, precision: 0.012 }, FINE = { runs: 24, precision: 0.005 };
/** Less than this is noise of the battles. */
const WORTH = 1.012;

const weaponRow = (name: string | null, ranged: boolean, age: number) => {
    const rows = Object.values(libs.weaponLibrary) as any[];
    const own = name ? weapons[name] : null;
    const at = (a: number, i: number) => rows.find((w) => w.ItemId.Age === a && w.ItemId.Idx === i && w.ItemId.Type === 'Weapon');
    const row = own && at(own[0], own[1]);
    if (row && row.IsRanged === ranged) return row;
    // Of the other kind: the usual one of the same age, or of the nearest age that has any.
    const kind = rows.filter((w) => w.ItemId.Type === 'Weapon' && w.IsRanged === ranged);
    const near = Math.min(...kind.map((w) => Math.abs(w.ItemId.Age - age)));
    const same = kind.filter((w) => Math.abs(w.ItemId.Age - age) === near).sort((a, b) => a.WindupTime - b.WindupTime);
    return same[Math.floor(same.length / 2)];
};

/** The account with its damage and health taken apart from its substats. */
class Fighter {
    private readonly damage: number;
    private readonly health: number;
    private readonly libs: any;
    private readonly profile: any;

    constructor(private readonly account: Account) {
        const g = (k: string) => (account.stats[k] ?? 0) / 100;
        this.damage = account.damage / (1 + g('damage')) / (1 + g(account.ranged ? 'ranged_damage' : 'melee_damage'));
        this.health = account.health / (1 + g('health'));
        // The popup of a skill prints its numbers with level, ascension and tech in them.
        const skills: any = {};
        for (const s of account.skills) {
            skills[s.id] = { ...libs.skillLibrary[s.id], DamagePerLevel: [s.damage], HealthPerLevel: [s.health] };
        }
        this.libs = { ...libs, skillLibrary: skills };
        const mount = account.mount ? mounts[account.mount] : null;
        this.profile = {
            mount: { active: mount ? { rarity: mount[0], id: mount[1] } : null },
            skills: { equipped: account.skills.map((s) => ({ id: s.id, level: 1 })) },
        };
    }

    private aggregate(stats: Stats, ranged: boolean, scale: number): any {
        const a = this.account, g = (k: string) => (stats[k] ?? 0) / 100;
        const w = weaponRow(a.weapon, ranged, a.weapon ? weapons[a.weapon][0] : 5);
        const p = libs.projectilesLibrary[String(w.ProjectileId)];
        // A melee weapon has a higher base damage than a ranged one of the same age and level.
        const other = ranged === a.ranged ? 0 : a.weaponDamage * (ranged ? 1 / meleeBase - 1 : meleeBase - 1);
        return {
            totalDamage: (this.damage + other) * scale * (1 + g('damage')) * (1 + g(ranged ? 'ranged_damage' : 'melee_damage')),
            totalHealth: this.health * scale * (1 + g('health')),
            attackSpeedMultiplier: 1 + g('attack_speed'), criticalChance: Math.min(1, g('critical_chance')),
            criticalDamage: 1.2 + g('critical_damage'), blockChance: g('block_chance'),
            doubleDamageChance: Math.min(1, g('double_chance')), lifeSteal: g('lifesteal'), healthRegen: g('health_regen'),
            moveSpeed: a.moveSpeed / 100, nthAttackDamageMulti: a.nthAttack / 100, nthAttackInterval: 5,
            weaponAttackRange: w.AttackRange, weaponWindupTime: w.WindupTime, weaponAttackDuration: 1.5,
            isRangedWeapon: ranged, hasProjectile: ranged && w.ProjectileId >= 0,
            projectileSpeed: p?.Speed, projectileRadius: p?.CollisionRadius, projectileAffectedByGravity: p?.AffectedByGravity,
            isAiming: w.IsAiming, weaponHandOffset: { x: w.Hand.X, y: w.Hand.Y }, weaponMuzzleOffset: { x: w.Offset.X, y: w.Offset.Y },
            skillDamageMultiplier: scale * (1 + g('skill_damage')), skillHealthMultiplier: scale * (1 + g('skill_damage')),
            secondaryDamageMulti: g('damage'), secondaryHealthMulti: g('health'), skillCooldownReduction: Math.min(0.9, g('skill_cooldown')),
        };
    }

    /** As the league takes it. */
    opponent(pets: number, tag: string): any {
        const agg = this.aggregate(this.account.stats, this.account.ranged, 1);
        const spec = playerUnitSpec(agg, { x: 0, y: 0 }, 'league');
        const equipped = this.account.skills.map((s) => ({ id: s.id, level: 1 }));
        return {
            name: tag,
            loadout: {
                health: this.account.health, stats: spec.stats, attackRange: spec.attackRange, windupTime: spec.windupTime,
                attackDuration: spec.attackDuration, projectile: spec.projectile, nthAttackInterval: spec.nthAttackInterval,
                petCount: pets, skillCount: equipped.length, hasMount: true, tag,
            },
            skills: skillSpecs(agg, equipped, this.libs.skillLibrary, true, 'league'),
        };
    }

    wins(stats: Stats, ranged: boolean, stage: number, runs: number, scale = 1): number {
        const b = line[stage];
        return mainBattleWins(this.aggregate(stats, ranged, scale), this.profile, b.ageIdx, b.battleIdx, b.difficulty, this.libs, 1, runs)!.wins / runs;
    }

    /** The furthest battle it wins at least half of the time. */
    limit(): number {
        const { stats, ranged } = this.account;
        const cleared = (i: number) => i < 0 || (i < line.length && this.wins(stats, ranged, i, 10) >= 0.5);
        let low = -1, high = line.length;
        while (high - low > 1) {
            const middle = (low + high) >> 1;
            if (cleared(middle)) low = middle; else high = middle;
        }
        return low;
    }

    /** Smallest scale that wins half of the battles at a stage, as a logarithm. */
    need(stats: Stats, ranged: boolean, stage: number, around: number, how = FINE): number {
        const wins = (x: number) => this.wins(stats, ranged, stage, how.runs, Math.exp(x)) >= 0.5;
        let width = 0.06, low = around, high = around;
        if (wins(around)) do { high = low; low -= width; width *= 2; } while (wins(low) && low > -12);
        else do { low = high; high += width; width *= 2; } while (!wins(high) && high < 12);
        while (high - low > how.precision) {
            const middle = (low + high) / 2;
            if (wins(middle)) high = middle; else low = middle;
        }
        return (low + high) / 2;
    }
}

function sum(rolls: Roll[], fixed: Stats): Stats {
    const out = { ...fixed };
    for (const r of rolls) out[r.stat] = (out[r.stat] ?? 0) + r.value;
    return out;
}

class Search {
    private readonly fighter: Fighter;
    private readonly fixed: Stats;
    private readonly stages: number[];
    private readonly base: number[];
    private readonly known = new Map<string, number>();
    /** Where the last measurement ended up, as a logarithm: the next one is near it. */
    private guess = 0;
    readonly limit: number;
    private ranged = true;
    private rolls: Roll[] = [];
    private reached = 1;
    private aim: Counts | null = null;

    constructor(private readonly account: Account) {
        this.fighter = new Fighter(account);
        this.limit = this.fighter.limit();
        this.stages = [...new Set(STAGES.map((d) => Math.min(Math.max(this.limit + d, 0), line.length - 1)))];
        this.base = this.stages.map((s) => this.fighter.need(account.stats, account.ranged, s, 0));
        // What the totals have beyond the rolls that were scanned stays as it is.
        this.fixed = { ...account.stats };
        for (const r of account.rolls) this.fixed[r.stat] = Math.max(0, (this.fixed[r.stat] ?? 0) - r.value);
    }

    /** Relative to the account as it is: 1.1 could do with 10% less of everything. */
    strength(rolls: Roll[], ranged: boolean, rough = false): number {
        const stats = sum(rolls, this.fixed);
        const key = `${ranged}${rough}` + JSON.stringify(Object.keys(stats).sort().map((k) => [k, +stats[k].toFixed(3)]));
        let value = this.known.get(key);
        if (value === undefined) {
            const stages = rough ? [this.stages.length >> 1] : this.stages.map((_, i) => i);
            const each = stages.map((i) => (
                this.base[i] - this.fighter.need(stats, ranged, this.stages[i], this.base[i] - this.guess, rough ? ROUGH : FINE)
            ));
            value = Math.exp(each.reduce((a, b) => a + b, 0) / each.length);
            if (!rough) this.guess = Math.log(value);
            this.known.set(key, value);
        }
        return value;
    }

    /** The best single replacement among the least useful rolls and the most useful substats. */
    private next(rolls: Roll[], ranged: boolean, useful: string[], breadth: number, may: (r: Roll) => boolean = () => true): { rolls: Roll[]; strength: number; step: Step } | null {
        const { most, quality } = this.account;
        const kept = rolls.map((r, i) => ({ i, fixed: r.fixed, left: r.fixed || !may(r) ? 0 : this.strength(rolls.filter((_, j) => j !== i), ranged, true) }))
            .filter((r) => !r.fixed && may(rolls[r.i])).sort((a, b) => b.left - a.left).slice(0, breadth);
        const added = useful.map((stat) => ({
            stat, gives: this.strength([...rolls, { piece: '', stat, value: most[stat] * quality, fixed: false }], ranged, true),
        })).sort((a, b) => b.gives - a.gives).slice(0, breadth);
        let best: { rolls: Roll[]; strength: number; step: Step } | null = null;
        for (const { i } of kept) for (const { stat } of added) {
            const old = rolls[i];
            // An item does not roll the same substat twice, and a better roll of the same is no plan.
            if (rolls.some((r) => r.piece === old.piece && r.stat === stat)) continue;
            const value = most[stat] * quality;
            const changed = rolls.map((r, j) => (j === i ? { ...old, stat, value } : r));
            const strength = this.strength(changed, ranged);
            if (!best || strength > best.strength) {
                best = { rolls: changed, strength, step: { piece: old.piece, from: old.stat, to: stat, value, strength } };
            }
        }
        return best;
    }

    /** The account as it is, with a weapon of this kind. */
    begin(ranged: boolean, aim: Counts | null = null): number {
        this.ranged = ranged;
        this.aim = aim;
        this.rolls = this.account.rolls;
        this.reached = this.strength(this.rolls, ranged);
        return this.reached;
    }

    private counts(): Counts {
        const out: Counts = {};
        for (const r of this.rolls) if (!r.fixed) out[r.stat] = (out[r.stat] ?? 0) + 1;
        return out;
    }

    /** With this many rolls of each: the best of the player's own stay, the rest are new ones. */
    whole(aim: Counts, ranged: boolean, rough: boolean): number {
        const rolls = this.account.rolls.filter((r) => r.fixed);
        for (const [stat, count] of Object.entries(aim)) {
            const own = this.account.rolls.filter((r) => !r.fixed && r.stat === stat).sort((a, b) => b.value - a.value).slice(0, count);
            const value = this.account.most[stat] * this.account.quality;
            rolls.push(...own, ...Array.from({ length: count - own.length }, () => ({ piece: '', stat, value, fixed: false })));
        }
        return this.strength(rolls, ranged, rough);
    }

    /** The best next replacement on the way to the build that is aimed at. Null once it is there. */
    private towards(aim: Counts): Step | null {
        const now = this.counts();
        const useful = Object.keys(aim).filter((stat) => (now[stat] ?? 0) < aim[stat]);
        const spare = (r: Roll) => (now[r.stat] ?? 0) > (aim[r.stat] ?? 0);
        const best = this.next(this.rolls, this.ranged, useful, 4, spare);
        if (!best) return null;
        this.rolls = best.rolls;
        this.reached = best.strength;
        return best.step;
    }

    /** Replaces one more roll: the least useful one by the most useful one. Null when nothing helps. */
    step(): Step | null {
        if (this.aim) return this.towards(this.aim);
        const useful = Object.keys(this.account.most).filter((k) => k !== (this.ranged ? 'melee_damage' : 'ranged_damage'));
        let best = this.next(this.rolls, this.ranged, useful, 3);
        // Look further before giving up: the rough ranking is noisy.
        if (!best || best.strength < this.reached * WORTH) best = this.next(this.rolls, this.ranged, useful, 5);
        if (!best || best.strength < this.reached * WORTH) return null;
        this.rolls = best.rolls;
        this.reached = best.strength;
        return best.step;
    }
}

let search: Search | null = null;

/** How many of the same seeded fights the first of two accounts wins, and how many end even. */
(globalThis as any).duel = (one: string, other: string, runs: number) => {
    const rules = pvpConfigFromJson(files.pvpBaseConfig)!;
    const [a, b] = [one, other].map((text, i) => new Fighter(JSON.parse(text)).opponent(3, String(i)));
    let wins = 0, draws = 0, seconds = 0;
    for (let seed = 1; seed <= runs; seed++) {
        const end = new PvpBattle(a, b, rules, runSeed(seed)).run();
        if (end.outcome === 'p1') wins++; else if (end.outcome === 'draw') draws++;
        seconds += end.seconds;
    }
    return JSON.stringify({ wins, draws, seconds: seconds / runs });
};

/** Called from Python with JSON in and JSON out, in steps so that it can be stopped in between. */
(globalThis as any).start = (account: string) => {
    search = new Search(JSON.parse(account));
    return JSON.stringify({ stage: search.limit < 0 ? null : questBattleLabel(line[search.limit]) });
};
(globalThis as any).begin = (ranged: boolean, aim: string | null) => search!.begin(ranged, aim ? JSON.parse(aim) : null);
(globalThis as any).whole = (aim: string, ranged: boolean, rough: boolean) => search!.whole(JSON.parse(aim), ranged, rough);
(globalThis as any).step = () => JSON.stringify(search!.step());
