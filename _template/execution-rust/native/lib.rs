//! The native half of `kimnt93-demo-rust`: the lot arithmetic of the split.
//!
//! The Python package (`src/vth/community_kimnt93/demo_rust/__init__.py`) holds the algorithm and
//! calls [`first_lots`] through the `_native` module. The code here is pure: no clock, no file,
//! no network, no thread.

/// The lots of the first child of a parent of `total` whole lots: half of them, rounded down.
/// `None` when the parent cannot be split into two children of at least one lot each.
pub fn first_lots(total: u64) -> Option<u64> {
    let first = total / 2;
    if first == 0 {
        None
    } else {
        Some(first)
    }
}

#[cfg(feature = "python")]
mod python {
    use pyo3::prelude::*;

    /// The lots of the first child of a parent of `total` lots, or `None` (see the Rust doc).
    #[pyfunction]
    fn first_lots(total: u64) -> Option<u64> {
        super::first_lots(total)
    }

    #[pymodule]
    fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
        module.add_function(wrap_pyfunction!(first_lots, module)?)?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::first_lots;

    #[test]
    fn half_of_an_even_parent() {
        assert_eq!(first_lots(10), Some(5));
    }

    #[test]
    fn the_rest_takes_the_odd_lot() {
        assert_eq!(first_lots(3), Some(1));
    }

    #[test]
    fn one_lot_cannot_be_split() {
        assert_eq!(first_lots(0), None);
        assert_eq!(first_lots(1), None);
    }

    #[test]
    fn the_largest_parent_does_not_overflow() {
        assert_eq!(first_lots(u64::MAX), Some(u64::MAX / 2));
    }
}
