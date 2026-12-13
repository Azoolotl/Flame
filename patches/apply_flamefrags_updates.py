from pathlib import Path

root = Path("build-input/flamefrags-combat-master/src/main/java/com/kuku/flamefrags")
entity_path = root / "FlameFragsEntity.java"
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

# Ensure fields exist (the base API-corrected project has the original combat fields).
field_anchor = "    private boolean totemAvailable = true;"
if "private int appleUseTicks;" not in source:
    source = source.replace(field_anchor, field_anchor + """
    private ItemStack shieldStack = ItemStack.EMPTY;
    private int appleUseTicks;
    private int appleCooldown;
    private int webCooldown;
    private boolean criticalJumpPending;
""")

source = source.replace(".add(EntityAttributes.MAX_HEALTH, 100.0)",
                        ".add(EntityAttributes.MAX_HEALTH, 80.0)")

# Save the shield so it can be restored after the apple use animation.
old_shield = """        this.equipStack(EquipmentSlot.OFFHAND, enchanted(Items.SHIELD, enchantments,
                Enchantments.UNBREAKING, 3, Enchantments.MENDING, 1));"""
new_shield = """        this.shieldStack = enchanted(Items.SHIELD, enchantments,
                Enchantments.UNBREAKING, 3, Enchantments.MENDING, 1);
        this.equipStack(EquipmentSlot.OFFHAND, this.shieldStack.copy());"""
if old_shield in source:
    source = source.replace(old_shield, new_shield)

# Independent cooldowns, decremented once per server tick.
if "if (appleCooldown > 0) appleCooldown--;" not in source:
    source = source.replace("        if (pearlCooldown > 0) pearlCooldown--;",
                            "        if (pearlCooldown > 0) pearlCooldown--;\n"
                            "        if (appleCooldown > 0) appleCooldown--;\n"
                            "        if (webCooldown > 0) webCooldown--;")

source = replace_method(source, "    private void handleHealing() {", """    private void handleHealing() {
        // Keep the apple in-hand for the full vanilla eating animation.
        if (appleUseTicks > 0) {
            appleUseTicks--;
            if (appleUseTicks == 0) {
                this.stopUsingItem();
                if (!shieldStack.isEmpty()) {
                    this.equipStack(EquipmentSlot.OFFHAND, shieldStack.copy());
                }
            }
            return;
        }

        float health = this.getHealth();
        float max = this.getMaxHealth();

        // Eat an actual golden apple at 65% health or lower. Vanilla item use
        // applies the apple's healing, regeneration and absorption at completion.
        if (health <= max * 0.65F && apples > 0 && appleCooldown == 0) {
            apples--;
            this.equipStack(EquipmentSlot.OFFHAND, new ItemStack(Items.GOLDEN_APPLE));
            this.setCurrentHand(Hand.OFF_HAND);
            this.swingHand(Hand.OFF_HAND);
            appleUseTicks = 32;
            appleCooldown = 240; // 12 seconds between apples
            return;
        }

        // Keep the healing potion as an emergency fallback once all apples are gone.
        if (health <= max * 0.28F && apples == 0 && healingPotion > 0) {
            healingPotion--;
            this.heal(10.0F);
            this.addStatusEffect(new StatusEffectInstance(StatusEffects.REGENERATION, 100, 0));
            this.swingHand(Hand.MAIN_HAND);
        }
    }""")

if "private boolean isEatingGoldenApple(PlayerEntity player)" not in source:
    insert = """
    private boolean isEatingGoldenApple(PlayerEntity player) {
        if (!player.isUsingItem()) return false;
        ItemStack active = player.getActiveItem();
        return active.isOf(Items.GOLDEN_APPLE) || active.isOf(Items.ENCHANTED_GOLDEN_APPLE);
    }

"""
    source = source.replace("    private void handleIncomingDamage", insert + "    private void handleIncomingDamage")

# If multiple opponents are present, prioritize the one actively eating an apple.
source = replace_method(source, "    private PlayerEntity findTarget(ServerWorld world) {", """    private PlayerEntity findTarget(ServerWorld world) {
        List<ServerPlayerEntity> candidates = world.getPlayers().stream()
                .filter(player -> player.isAlive() && !player.isSpectator() && !player.isCreative())
                .filter(player -> player.squaredDistanceTo(this) <= ACQUIRE_RANGE * ACQUIRE_RANGE)
                .toList();
        return candidates.stream()
                .min(Comparator.<ServerPlayerEntity>comparingInt(player -> isEatingGoldenApple(player) ? 0 : 1)
                        .thenComparingDouble(this::squaredDistanceTo))
                .orElse(null);
    }""")

source = replace_method(source, "    private void moveAndStrafe(PlayerEntity target, double distance) {", """    private void moveAndStrafe(PlayerEntity target, double distance) {
        // Immediately sprint at anyone attempting to eat a golden apple.
        if (isEatingGoldenApple(target)) {
            this.setSprinting(true);
            this.getNavigation().startMovingTo(target, 1.55);
            return;
        }

        if (distance > 2.65) {
            this.getNavigation().startMovingTo(target, distance > 8.0 ? 1.28 : 1.12);
        } else if (distance < 1.75) {
            this.getNavigation().startMovingTo(target, 0.82);
        } else {
            this.getNavigation().stop();
        }

        if (strafeTimer == 0) {
            facingSide *= -1;
            strafeTimer = 14 + this.random.nextInt(13);
        }

        Vec3d toward = target.getEntityPos().subtract(this.getEntityPos()).normalize();
        Vec3d side = new Vec3d(-toward.z, 0.0, toward.x)
                .multiply(facingSide * (distance < 4.5 ? 0.105 : 0.055));
        this.addVelocity(side.x, 0.0, side.z);

        if (distance < 6.0 && this.age % 32 < 4) {
            this.addVelocity(side.x * 1.7, 0.0, side.z * 1.7);
        }
    }""")

source = replace_method(source, "    private void attemptAttack(ServerWorld world, PlayerEntity target, double distance) {", """    private void attemptAttack(ServerWorld world, PlayerEntity target, double distance) {
        final double attackRange = 2.8;
        if (distance > attackRange || attackCooldown > 0) return;

        boolean targetBlocking = target.isBlocking();
        if (targetBlocking && !axeStack.isEmpty()) {
            this.equipStack(EquipmentSlot.MAINHAND, axeStack.copy());
            axeSwapTicks = 10;
        } else if (!swordStack.isEmpty() && axeSwapTicks == 0) {
            this.equipStack(EquipmentSlot.MAINHAND, swordStack.copy());
        }

        // Every third landed hit, jump and hold the swing until descending.
        if (criticalJumpPending) {
            if (this.isOnGround()) {
                criticalJumpPending = false;
            } else if (this.getVelocity().y >= -0.035) {
                attackCooldown = 1;
                return;
            }
        }

        if (!criticalJumpPending && this.isOnGround() && ticksSinceJump == 0
                && distance > 1.45 && attacksLanded % 3 == 2) {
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
                // Player-style falling critical bonus for a mob attack.
                float bonus = (float) this.getAttributeValue(EntityAttributes.ATTACK_DAMAGE) * 0.5F;
                target.damage(world, this.getDamageSources().mobAttack(this), bonus);
                criticalJumpPending = false;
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

source = replace_method(source, "    private void handleUtility(ServerWorld world, PlayerEntity target, double distance) {", """    private void handleUtility(ServerWorld world, PlayerEntity target, double distance) {
        // Web the opponent at their feet. This independent timer is exactly 200 ticks.
        if (webs > 0 && webCooldown == 0 && distance >= 1.5 && distance <= 4.8
                && target.isOnGround() && !target.isTouchingWater()) {
            BlockPos webPos = target.getBlockPos();
            BlockState state = world.getBlockState(webPos);
            if (state.isAir() || state.isReplaceable()) {
                world.setBlockState(webPos, Blocks.COBWEB.getDefaultState(), 3);
                webs--;
                webCooldown = 200;
                return;
            }
        }

        if (utilityCooldown > 0) return;

        if (pearls > 0 && pearlCooldown == 0 && distance > 9.0 && distance < 28.0
                && this.random.nextInt(35) == 0) {
            throwPearl(world, target);
            pearls--;
            pearlCooldown = 160;
            utilityCooldown = 80;
        }
    }""")

# Persist kit quantities and cooldowns using the 1.21.11 ReadView/WriteView API.
if "protected void writeCustomData(WriteView view)" in source:
    source = replace_method(source, "    protected void writeCustomData(WriteView view) {", """    protected void writeCustomData(WriteView view) {
        super.writeCustomData(view);
        view.putInt("FlameFragsApples", apples);
        view.putInt("FlameFragsPearls", pearls);
        view.putInt("FlameFragsWebs", webs);
        view.putInt("FlameFragsHealingPotion", healingPotion);
        view.putBoolean("FlameFragsTotemAvailable", totemAvailable);
        view.putInt("FlameFragsAttacksLanded", attacksLanded);
        view.putInt("FlameFragsAppleCooldown", appleCooldown);
        view.putInt("FlameFragsWebCooldown", webCooldown);
    }""")
    source = replace_method(source, "    protected void readCustomData(ReadView view) {", """    protected void readCustomData(ReadView view) {
        super.readCustomData(view);
        apples = view.getInt("FlameFragsApples", 3);
        pearls = view.getInt("FlameFragsPearls", 2);
        webs = view.getInt("FlameFragsWebs", 2);
        healingPotion = view.getInt("FlameFragsHealingPotion", 1);
        totemAvailable = view.getBoolean("FlameFragsTotemAvailable", true);
        attacksLanded = view.getInt("FlameFragsAttacksLanded", 0);
        appleCooldown = view.getInt("FlameFragsAppleCooldown", 0);
        webCooldown = view.getInt("FlameFragsWebCooldown", 0);
        if (this.getEntityWorld() instanceof ServerWorld serverWorld) {
            Registry<Enchantment> enchantments = serverWorld.getRegistryManager().getOrThrow(RegistryKeys.ENCHANTMENT);
            rebuildWeaponStacks(enchantments);
            this.shieldStack = enchanted(Items.SHIELD, enchantments,
                    Enchantments.UNBREAKING, 3, Enchantments.MENDING, 1);
        }
    }""")
else:
    raise RuntimeError("Expected API-corrected ReadView/WriteView persistence methods were not found.")

entity_path.write_text(source)
print("Patched", entity_path)
