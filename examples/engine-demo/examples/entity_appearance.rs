//! Safe SDK assertions driven by verify/entity-appearance/fixture.cpp.
use metamod_sdk_rs::prelude::*;
use std::ffi::CString;

#[derive(Default)]
struct Appearance {
    registered: bool,
    announced: bool,
    phase: u8,
    snapshots: Vec<EntityAppearance>,
    deactivated: bool,
}

#[metamod_plugin(
    name = "SDK Appearance Probe",
    version = "1",
    author = "metamod-sdk-rs contributors",
    log_tag = "APPPROBE"
)]
impl Plugin for Appearance {
    fn start_frame(&mut self, ctx: &mut Context<'_>) {
        if !self.registered {
            self.registered = ctx
                .server()
                .register_command(console_name!(c"sdk_appearance_check"))
                .is_ok();
        }
        if self.registered && !self.announced {
            self.announced = true;
            ctx.server().print(c"APPEARANCE READY\n");
        }
    }

    fn server_command(&mut self, ctx: &mut Context<'_>, command: &Command) {
        let passed = self.check(ctx, command);
        ctx.server().print(match (passed, self.phase) {
            (true, 1) => c"APPEARANCE LIVE PASS\n",
            (true, 2) => c"APPEARANCE CHANGED PASS\n",
            (true, 3) => c"APPEARANCE RETIRED PASS\n",
            (true, 4) => c"APPEARANCE REUSED PASS\n",
            _ => c"APPEARANCE FAIL snapshot assertion\n",
        });
    }

    fn server_deactivate(&mut self, ctx: &mut Context<'_>) {
        self.deactivated = self.phase == 4 && self.stale(ctx);
    }

    fn server_activate(&mut self, ctx: &mut Context<'_>) {
        if !self.snapshots.is_empty() {
            ctx.server()
                .print(if self.deactivated && self.stale(ctx) && self.owned() {
                    c"APPEARANCE MAP PASS\n"
                } else {
                    c"APPEARANCE FAIL stale map identity or owned data\n"
                });
        }
        self.phase = 0;
        self.snapshots.clear();
        self.deactivated = false;
        self.announced = false;
    }
}

impl Appearance {
    fn stale(&self, ctx: &Context<'_>) -> bool {
        self.snapshots.iter().all(|snapshot| {
            !ctx.is_entity_current(snapshot.entity)
                && ctx.entity_appearance(snapshot.entity).is_none()
        })
    }

    fn owned(&self) -> bool {
        self.snapshots
            .iter()
            .enumerate()
            .all(|(index, snapshot)| fields_match(snapshot, (index + 1) as u8))
    }

    fn check(&mut self, ctx: &Context<'_>, command: &Command) -> bool {
        let integer = |arg| command.arg(arg)?.to_str().ok()?.parse::<i32>().ok();
        let (Some(index), Some(model), Some(phase)) = (integer(0), integer(1), command.arg(2))
        else {
            return false;
        };
        if !self.owned() {
            return false;
        }
        if phase.to_bytes() == b"retired" {
            if self.phase != 2
                || self.snapshots.len() != 2
                || !self.stale(ctx)
                || ctx.entity_at(index).ok().flatten().is_some()
            {
                return false;
            }
            self.phase = 3;
            return true;
        }
        let Some(entity) = ctx.entity_at(index).ok().flatten() else {
            return false;
        };
        let Some(snapshot) = ctx.entity_appearance(entity) else {
            return false;
        };
        if let Ok(message) = CString::new(format!(
            "APPEARANCE OBSERVED phase={phase:?} expected_model={model} snapshot={snapshot:?}\n"
        )) {
            ctx.server().print(&message);
        }
        let expected = match (phase.to_bytes(), self.phase) {
            (b"live", 0) => 1,
            (b"changed", 1) => 2,
            (b"reused", 3) => 3,
            _ => return false,
        };
        if snapshot.entity != entity
            || snapshot.model_index != model
            || model <= 0
            || !fields_match(&snapshot, expected)
        {
            return false;
        }
        if let Some(first) = self.snapshots.first() {
            if expected == 2 {
                if entity != first.entity || snapshot.model_index == first.model_index {
                    return false;
                }
            } else if entity == first.entity
                || entity.index() != first.entity.index()
                || !self.stale(ctx)
                || snapshot.model_index != first.model_index
            {
                return false;
            }
        }
        self.snapshots.push(snapshot);
        self.phase = if expected == 3 { 4 } else { expected };
        true
    }
}

fn fields_match(snapshot: &EntityAppearance, phase: u8) -> bool {
    let number = i32::from(phase);
    let value = f32::from(phase);
    snapshot.model_name.as_deref()
        == Some(if phase == 2 {
            c"models/disc_hard.mdl"
        } else {
            c"models/disc.mdl"
        })
        && snapshot.skin == number
        && snapshot.body == number + 1
        && snapshot.effects == 128
        && snapshot.sequence == number + 2
        && snapshot.gait_sequence == number + 3
        && snapshot.frame == value + 0.5
        && snapshot.animation_time == value + 0.25
        && snapshot.frame_rate == value + 0.75
        && snapshot.controllers == [phase, phase + 1, phase + 2, phase + 3]
        && snapshot.blending == [phase + 4, phase + 5]
        && snapshot.scale == value + 0.5
        && snapshot.render_mode == 1
        && snapshot.render_amount == value + 10.5
        && snapshot.render_color == [value, value + 1.0, value + 2.0]
        && snapshot.render_fx == 0
        && snapshot.colormap == number + 100
}
