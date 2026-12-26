//! Regenerate `rcv_db_py.pyi` (the type stubs for the extension module).
//!
//! ```sh
//! cargo run --no-default-features --bin stub_gen
//! ```
//!
//! `--no-default-features` drops `pyo3/extension-module`, so this binary links
//! against libpython instead of leaving the `Py*` symbols to the interpreter
//! that loads the `.so`.

use pyo3_stub_gen::Result;

fn main() -> Result<()> {
    // `stub_info` is the function defined by each module's
    // `define_stub_info_gatherer!` macro. Every one of them collects the same
    // process-wide inventory, so any of them would do; the list below keeps the
    // call sites explicit (and mirrors how the crate is laid out).
    rcv_db_py::rows::stub_info()?.generate()?;
    rcv_db_py::api::misc::stub_info()?.generate()?;
    rcv_db_py::api::users::stub_info()?.generate()?;
    rcv_db_py::api::polls::stub_info()?.generate()?;
    rcv_db_py::api::votes::stub_info()?.generate()?;
    rcv_db_py::api::whitelists::stub_info()?.generate()?;
    rcv_db_py::api::payments::stub_info()?.generate()?;
    rcv_db_py::api::contexts::stub_info()?.generate()?;
    Ok(())
}
