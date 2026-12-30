//! Subnormal numbers read and written as zero while a kernel runs. A filter
//! left ringing in silence decays into them (under 2.2e-308), and an x86
//! core takes ~100 cycles over each: the same filter ran 10x slower over
//! the gaps in a vocal than over the voice. Nothing that small survives a
//! stem's float32.

/// Flush-to-zero for this thread until dropped; the caller's own mode is
/// then put back. A no-op on an architecture without the switch (wasm).
pub struct FlushToZero {
    #[cfg(any(target_arch = "x86_64", target_arch = "aarch64"))]
    saved: Word,
}

#[cfg(target_arch = "x86_64")]
type Word = u32;
#[cfg(target_arch = "aarch64")]
type Word = u64;

/// MXCSR's FTZ (results) and DAZ (operands).
#[cfg(target_arch = "x86_64")]
const FLUSH: Word = (1 << 15) | (1 << 6);
/// FPCR's FZ: both.
#[cfg(target_arch = "aarch64")]
const FLUSH: Word = 1 << 24;

#[cfg(target_arch = "x86_64")]
fn read() -> Word {
    let mut w: Word = 0;
    // SAFETY: stores the control register into `w`, nothing else.
    unsafe { std::arch::asm!("stmxcsr [{}]", in(reg) &mut w, options(nostack, preserves_flags)) };
    w
}

#[cfg(target_arch = "x86_64")]
fn write(w: Word) {
    // SAFETY: `w` is a word `read` gave, with only FTZ and DAZ added.
    unsafe { std::arch::asm!("ldmxcsr [{}]", in(reg) &w, options(nostack, preserves_flags)) };
}

#[cfg(target_arch = "aarch64")]
fn read() -> Word {
    let w: Word;
    // SAFETY: reads the control register.
    unsafe {
        std::arch::asm!("mrs {}, fpcr", out(reg) w, options(nomem, nostack, preserves_flags))
    };
    w
}

#[cfg(target_arch = "aarch64")]
fn write(w: Word) {
    // SAFETY: `w` is a word `read` gave, with only FZ added.
    unsafe { std::arch::asm!("msr fpcr, {}", in(reg) w, options(nostack, preserves_flags)) };
}

impl FlushToZero {
    #[allow(clippy::new_without_default)]
    pub fn new() -> Self {
        #[cfg(any(target_arch = "x86_64", target_arch = "aarch64"))]
        {
            let saved = read();
            write(saved | FLUSH);
            Self { saved }
        }
        #[cfg(not(any(target_arch = "x86_64", target_arch = "aarch64")))]
        Self {}
    }
}

impl Drop for FlushToZero {
    fn drop(&mut self) {
        #[cfg(any(target_arch = "x86_64", target_arch = "aarch64"))]
        write(self.saved);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::hint::black_box;

    #[test]
    fn subnormals_are_zero_inside_and_themselves_again_after() {
        let half = || black_box(f64::MIN_POSITIVE) * black_box(0.5);
        assert!(half() > 0.0);
        {
            let _ftz = FlushToZero::new();
            assert_eq!(half(), 0.0);
        }
        assert!(half() > 0.0);
    }
}
