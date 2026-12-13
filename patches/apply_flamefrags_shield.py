from pathlib import Path

entity_path = Path("build-input/flamefrags-combat-master/src/main/java/com/kuku/flamefrags/FlameFragsEntity.java")
source = entity_path.read_text()

def replace_method(text, signature, replacement):
    start = text.index(signature)
    brace = text.index("{", start)
    depth = 0
    for i in range(brace, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[:start] + replacement + text[i + 1:]
    raise RuntimeError("Unclosed method: " + signature)

if "import net.minecraft.item.AxeItem;" not in source:
    source = source.replace("import net.minecraft.item.ItemStack;",
                            "import net.minecraft.item.ItemStack;\nimport net.minecraft.item.AxeItem;")

field_anchor = "    private boolean criticalJumpPending;"
if "private int shieldCooldownTicks;" not in source:
    source = source.replace(field_anchor, field_anchor + """
    private int shieldCooldownTicks;
    private int criticalPriorityTicks;
    private boolean shieldRaised;
    private boolean axeThreatActive;
""")

# Count down the shield-break lockout and the short post-shield critical priority window.
tick_anchor = "        if (webCooldown > 0) webCooldown--;"
if "if (shieldCooldownTicks > 0) shieldCooldownTicks--;" not in source:
    if tick_anchor not in source:
        raise RuntimeError("Could not find tick cooldown anchor")
    source = source.replace(tick_anchor, tick_anchor + """
        if (shieldCooldownTicks > 0) shieldCooldownTicks--;
        if (criticalPriorityTicks > 0) criticalPriorityTicks--;
""")

# Shield handling now runs after incoming damage is processed and a target is known.
source = source.replace("        handleShieldWindow();\n", "")
if "handleShieldWindow(target, distance);" not in source:
    source = source.replace("        handleIncomingDamage(target);\n",
                            "        handleIncomingDamage(target);\n"
                            "        handleShieldWindow(target, distance);\n")

# Don't leave the shield raised if the target leaves acquisition range.
source = source.replace("        if (target == null) {\n            this.setTarget(null);",
                        "        if (target == null) {\n"
                        "            lowerShield(false);\n"
                        "            this.setTarget(null);")

source = replace_method(source, "    private void handleShieldWindow()", """    private boolean playerHasAxe(PlayerEntity player) {
        return player.getMainHandStack().getItem() instanceof AxeItem
                || player.getOffHandStack().getItem() instanceof AxeItem;
    }

    private void raiseShield() {
        if (shieldCooldownTicks > 0 || appleUseTicks > 0
                || !this.getOffHandStack().isOf(Items.SHIELD)) return;
        if (!this.isUsingItem()) {
            this.setCurrentHand(Hand.OFF_HAND);
        }
        shieldRaised = true;
    }

    private void lowerShield(boolean triggerCritical) {
        boolean wasRaised = shieldRaised || shieldTicks > 0;
        shieldRaised = false;
        shieldTicks = 0;
        // Do not interrupt the golden-apple eating action.
        if (appleUseTicks == 0 && this.isUsingItem()) {
            this.stopUsingItem();
        }
        if (triggerCritical && wasRaised) {
            criticalPriorityTicks = Math.max(criticalPriorityTicks, 80);
            criticalJumpPending = false;
        }
    }

    private void handleShieldWindow(PlayerEntity target, double distance) {
        boolean axeThreat = distance <= 3.0 && playerHasAxe(target);

        if (axeThreat) {
            if (!axeThreatActive) {
                axeThreatActive = true;
                shieldCooldownTicks = Math.max(shieldCooldownTicks, 100);
                boolean wasRaised = shieldRaised;
                lowerShield(false);
                if (wasRaised) criticalPriorityTicks = Math.max(criticalPriorityTicks, 80);
            }
            return;
        }

        axeThreatActive = false;

        if (shieldCooldownTicks > 0) {
            lowerShield(false);
            return;
        }

        // A shield window lasts up to 3 seconds after damage. A fresh hit refreshes it.
        if (shieldTicks > 0 && distance <= 3.0) {
            raiseShield();
            shieldTicks--;
            if (shieldTicks == 0) {
                lowerShield(true);
            }
        } else if (shieldRaised || shieldTicks > 0) {
            lowerShield(true);
        }
    }""")

source = replace_method(source, "    private void handleIncomingDamage(PlayerEntity target) {", """    private void handleIncomingDamage(PlayerEntity target) {
        float health = this.getHealth();
        if (health < previousHealth - 0.01F) {
            // Jump reset after being hit, while preserving the defender's spacing.
            if (this.isOnGround() && ticksSinceJump == 0) {
                Vec3d away = this.getEntityPos().subtract(target.getEntityPos()).normalize();
                Vec3d velocity = this.getVelocity();
                this.setVelocity(velocity.x + away.x * 0.14, 0.40, velocity.z + away.z * 0.14);
                ticksSinceJump = 15;
            }

            if (playerHasAxe(target)) {
                shieldCooldownTicks = 100;
                axeThreatActive = true;
                boolean wasRaised = shieldRaised;
                lowerShield(false);
                if (wasRaised) criticalPriorityTicks = Math.max(criticalPriorityTicks, 80);
            } else if (this.distanceTo(target) <= 3.0 && shieldCooldownTicks == 0
                    && this.getOffHandStack().isOf(Items.SHIELD)) {
                shieldTicks = 60;
                raiseShield();
            }
        }
    }""")

# Also register the attacker's held axe at damage time so the five-second disable
# works even if damage was delivered by a swing between AI ticks.
source = replace_method(source, "    public boolean damage(ServerWorld world, DamageSource source, float amount) {", """    public boolean damage(ServerWorld world, DamageSource source, float amount) {
        if (this.isInvulnerableTo(world, source)) return false;

        if (source.getAttacker() instanceof PlayerEntity attacker) {
            if (playerHasAxe(attacker)) {
                shieldCooldownTicks = 100;
                axeThreatActive = true;
                boolean wasRaised = shieldRaised;
                lowerShield(false);
                if (wasRaised) criticalPriorityTicks = Math.max(criticalPriorityTicks, 80);
                else criticalPriorityTicks = Math.max(criticalPriorityTicks, 60);
            } else if (this.distanceTo(attacker) <= 3.0 && shieldCooldownTicks == 0
                    && this.getOffHandStack().isOf(Items.SHIELD)) {
                shieldTicks = 60;
                raiseShield();
            }
        }

        // One Totem-like save: the bot can survive a lethal burst once, not repeatedly.
        if (totemAvailable && this.getHealth() <= amount) {
            totemAvailable = false;
            this.setHealth(1.0F);
            this.clearStatusEffects();
            this.addStatusEffect(new StatusEffectInstance(StatusEffects.REGENERATION, 900, 1));
            this.addStatusEffect(new StatusEffectInstance(StatusEffects.ABSORPTION, 100, 1));
            this.addStatusEffect(new StatusEffectInstance(StatusEffects.FIRE_RESISTANCE, 800, 0));
            return true;
        }
        return super.damage(world, source, amount);
    }""")

source = replace_method(source, "    private void attemptAttack(ServerWorld world, PlayerEntity target, double distance) {", """    private void attemptAttack(ServerWorld world, PlayerEntity target, double distance) {
        final double attackRange = 2.8;
        if (distance > attackRange || attackCooldown > 0) return;

        // While actively blocking, hold defence rather than cancelling the shield to swing.
        if (shieldRaised && this.isUsingItem()) return;

        boolean targetBlocking = target.isBlocking();
        if (targetBlocking && !axeStack.isEmpty()) {
            this.equipStack(EquipmentSlot.MAINHAND, axeStack.copy());
            axeSwapTicks = 10;
        } else if (!swordStack.isEmpty() && axeSwapTicks == 0) {
            this.equipStack(EquipmentSlot.MAINHAND, swordStack.copy());
        }

        // Once the defensive shield window ends, prioritize a falling critical.
        if (criticalJumpPending) {
            if (this.isOnGround()) {
                criticalJumpPending = false;
            } else if (this.getVelocity().y >= -0.035) {
                attackCooldown = 1;
                return;
            }
        }

        if (!criticalJumpPending && criticalPriorityTicks > 0 && this.isOnGround()
                && distance > 1.0) {
            Vec3d velocity = this.getVelocity();
            this.setVelocity(velocity.x, 0.42, velocity.z);
            criticalJumpPending = true;
            attackCooldown = 1;
            return;
        }

        // Retain occasional punish-crits outside the dedicated post-shield priority window.
        if (!criticalJumpPending && criticalPriorityTicks == 0 && this.isOnGround()
                && ticksSinceJump == 0 && distance > 1.45 && attacksLanded % 3 == 2) {
            Vec3d velocity = this.getVelocity();
            this.setVelocity(velocity.x, 0.42, velocity.z);
            criticalJumpPending = true;
            ticksSinceJump = 22;
            attackCooldown = 1;
            return;
        }

        boolean criticalWindow = !this.isOnGround() && this.getVelocity().y < -0.035
                && !this.isTouchingWater() && !this.isClimbing();
        boolean landed = this.tryAttack(world, target);
        this.swingHand(Hand.MAIN_HAND);
        if (landed) {
            attacksLanded++;
            if (criticalWindow) {
                float bonus = (float) this.getAttributeValue(EntityAttributes.ATTACK_DAMAGE) * 0.5F;
                target.damage(world, this.getDamageSources().mobAttack(this), bonus);
                criticalJumpPending = false;
                criticalPriorityTicks = 0;
            }

            Vec3d direction = target.getEntityPos().subtract(this.getEntityPos()).normalize();
            target.addVelocity(direction.x * 0.08, 0.04, direction.z * 0.08);
            sprintResetTicks = 2;
            if (attacksLanded % 2 == 0) {
                this.addVelocity(-direction.x * 0.10, 0.0, -direction.z * 0.10);
            }
            this.setSprinting(false);
        }
        attackCooldown = criticalWindow ? 19 : 17 + this.random.nextInt(5);
    }""")

entity_path.write_text(source)
print("Applied shield defence, axe-break lockout and post-shield critical priority.")
