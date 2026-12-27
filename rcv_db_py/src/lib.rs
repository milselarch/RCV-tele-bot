//! pyo3 bridge: exposes `rcv_db` to the rcv_bot python backend.
//!
//! Design rules (see `docs/rust_db_migration_plan.md`):
//!
//! * python calls **named functions**, never a query builder;
//! * every call releases the GIL and borrows its connection from the shared
//!   `r2d2` pool, so a slow query cannot stall the asyncio loop and a dead
//!   connection is replaced transparently;
//! * rows come back as immutable data (see [`rows`]), not live ORM objects;
//! * `DbError` maps onto a small python exception hierarchy.

pub mod api;
pub mod rows;

use std::sync::OnceLock;

use pyo3::exceptions::PyException;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use pyo3_stub_gen::derive::{gen_stub_pyclass, gen_stub_pymethods};

use rcv_db::errors::DbError;
use rcv_db::pool::{self, DbPool};
use rcv_db::MysqlConnection;

// Exceptions are part of the type stubs as well, so they use the stub
// generator's `create_exception!` wrapper rather than pyo3's own.
//
// Only the base class declares a fully-qualified pytype: subclasses list their
// parent as a bare name, which is what a stub inside the module needs. (The
// upstream wrapper would render the base as `builtins.RcvDbError`, since it
// spells every exception `TypeInfo::builtin(...)`.)
macro_rules! db_exception {
    ($name:ident, $base:ty, $doc:expr) => {
        pyo3::create_exception!(rcv_db_py, $name, $base, $doc);

        impl pyo3_stub_gen::PyStubType for $name {
            fn type_output() -> pyo3_stub_gen::TypeInfo {
                pyo3_stub_gen::TypeInfo::unqualified(stringify!($name))
            }
        }

        pyo3_stub_gen::inventory::submit! {
            pyo3_stub_gen::type_info::PyClassInfo {
                struct_id: std::any::TypeId::of::<$name>,
                pyclass_name: stringify!($name),
                module: Some("rcv_db_py"),
                doc: $doc,
                getters: &[],
                setters: &[],
                bases: &[|| <$base as pyo3_stub_gen::PyStubType>::type_output()],
                has_eq: false,
                has_ord: false,
                has_hash: false,
                has_str: false,
            }
        }
    };
}

db_exception!(RcvDbError, PyException, "Base class for rcv_db errors.");
db_exception!(NotFound, RcvDbError, "The requested row does not exist.");
db_exception!(DatabaseError, RcvDbError, "The database rejected the query.");
db_exception!(PoolError, RcvDbError, "No connection could be obtained from the pool.");
db_exception!(ConnectionError, RcvDbError, "The database server could not be reached (retryable).");
db_exception!(InternalError, RcvDbError, "Semantic failure inside rcv_db.");
db_exception!(VoterLimitReached, RcvDbError, "The poll is already at max_voters; the registration was rolled back.");

/// Handle for the bridge functions.
///
/// Everything in [`api`] is a `#[staticmethod]` on this class rather than a
/// module-level function, so that python can *name* the type:
/// `database/backend.py` annotates `rust()` as returning `Db`, and that
/// annotation is what makes every call site type-checked by mypy (a module
/// object has no nameable type, so `backend.rust()` would otherwise be `Any`).
#[gen_stub_pyclass]
#[pyclass(module = "rcv_db_py", frozen)]
pub struct Db;

#[gen_stub_pymethods]
#[pymethods]
impl Db {
    /// The handle itself carries no state: it is a namespace for the
    /// functions below and a type for python to annotate.
    #[new]
    fn new() -> Self {
        Db
    }
}

/// Process-wide connection pool, initialised once by [`api::misc::init_pool`].
static POOL: OnceLock<DbPool> = OnceLock::new();

pub(crate) fn to_pyerr(e: DbError) -> PyErr {
    match e {
        DbError::NotFound => NotFound::new_err("row not found"),
        DbError::Database(e) => DatabaseError::new_err(e.to_string()),
        // Both are transient: see `DbError::is_retryable`. They stay separate
        // types so python code can distinguish "server unreachable / still
        // starting" from "pool saturated".
        DbError::Connection(e) => ConnectionError::new_err(e.to_string()),
        DbError::Pool(e) => PoolError::new_err(e.to_string()),
        DbError::Internal(m) => InternalError::new_err(m),
        DbError::VoterLimitReached => VoterLimitReached::new_err(
            "poll voter limit reached",
        ),
    }
}

fn pool_ref() -> PyResult<&'static DbPool> {
    POOL.get().ok_or_else(|| {
        RcvDbError::new_err(
            "connection pool is not initialised; call init_pool(url) first",
        )
    })
}

/// Run `f` against a pooled connection with the GIL released.
pub(crate) fn with_conn<T, F>(py: Python<'_>, f: F) -> PyResult<T>
where
    F: for<'a> FnOnce(&'a mut MysqlConnection) -> Result<T, DbError> + Send,
    T: Send,
{
    let pool = pool_ref()?;
    py.detach(move || {
        let mut conn = pool::get(pool).map_err(to_pyerr)?;
        f(&mut conn).map_err(to_pyerr)
    })
}

/// Marker: set a nullable column to SQL `NULL`.
///
/// In an update object, omitting a field *or* passing `None` means "leave this
/// column alone", so clearing one needs a value no caller can pass by accident:
/// `users_update(1, UserUpdate(deleted_at=Clear()))`. Being a `Clear()` rather
/// than a `None` also keeps the stub typed — `Optional[datetime] | Clear`.
#[gen_stub_pyclass]
#[pyclass(module = "rcv_db_py", frozen)]
pub struct Clear;

#[gen_stub_pymethods]
#[pymethods]
impl Clear {
    #[new]
    fn new() -> Self {
        Clear
    }

    fn __repr__(&self) -> &'static str {
        "Clear()"
    }
}

// --- kwargs helpers --------------------------------------------------------
//
// Still used by the updates that keep a `**kwargs` signature
// (`payment_update`): `None` there means "leave this column alone", so a python
// `None` argument cannot be conflated with "not passed". These helpers keep the
// two apart: absent = skip, explicit `None` = set `NULL` (only where the column
// is nullable). `UserUpdate`/`PollUpdate` are typed objects and use `tri`
// instead.

/// Absent or `None` -> `None`; a value -> `Some(value)`.
pub(crate) fn get_opt<'py, T: FromPyObject<'py>>(
    kwargs: Option<&Bound<'py, PyDict>>,
    key: &str,
) -> PyResult<Option<T>> {
    match kwargs {
        Some(d) => match d.get_item(key)? {
            Some(v) if !v.is_none() => Ok(Some(v.extract::<T>()?)),
            _ => Ok(None),
        },
        None => Ok(None),
    }
}

/// Absent -> `None`; `None` -> `Some(None)`; value -> `Some(Some(v))`.
pub(crate) fn get_tri<'py, T: FromPyObject<'py>>(
    kwargs: Option<&Bound<'py, PyDict>>,
    key: &str,
) -> PyResult<Option<Option<T>>> {
    match kwargs {
        Some(d) => match d.get_item(key)? {
            Some(v) => {
                if v.is_none() {
                    Ok(Some(None))
                } else {
                    Ok(Some(Some(v.extract::<T>()?)))
                }
            }
            None => Ok(None),
        },
        None => Ok(None),
    }
}

/// A nullable column in a typed update: a value, or [`Clear`] for SQL `NULL`.
///
/// Wrapped in `Option` by the caller, where `None` means "leave the column
/// alone". `FromPyObject`/`PyStubType` are implemented so the stub spells the
/// real union (`typing.Optional[typing.Union[datetime.datetime, Clear]]`)
/// instead of degrading to `typing.Any`.
pub(crate) enum Clearable<T> {
    Value(T),
    Null,
}

impl<'py, T: FromPyObject<'py>> FromPyObject<'py> for Clearable<T> {
    fn extract_bound(ob: &Bound<'py, PyAny>) -> PyResult<Self> {
        if ob.is_instance_of::<Clear>() {
            return Ok(Clearable::Null);
        }
        Ok(Clearable::Value(ob.extract::<T>()?))
    }
}

impl<T: pyo3_stub_gen::PyStubType> pyo3_stub_gen::PyStubType for Clearable<T> {
    fn type_input() -> pyo3_stub_gen::TypeInfo {
        pyo3_stub_gen::TypeInfo::with_module(
            &format!("typing.Union[{}, Clear]", T::type_input()),
            "typing".into(),
        )
    }

    // never an output type (only ever an argument), but the trait wants it
    fn type_output() -> pyo3_stub_gen::TypeInfo {
        Self::type_input()
    }
}

/// `None` -> leave alone; `Clear()` -> set `NULL`; a value -> set it.
pub(crate) fn changeset<T>(value: Option<Clearable<T>>) -> Option<Option<T>> {
    value.map(|field| match field {
        Clearable::Value(v) => Some(v),
        Clearable::Null => None,
    })
}

/// Reject unknown keyword arguments so typos cannot silently no-op.
pub(crate) fn check_keys(
    kwargs: Option<&Bound<'_, PyDict>>,
    allowed: &[&str],
) -> PyResult<()> {
    if let Some(d) = kwargs {
        for (k, _) in d.iter() {
            let key: String = k.extract()?;
            if !allowed.contains(&key.as_str()) {
                return Err(PyErr::new::<pyo3::exceptions::PyTypeError, _>(format!(
                    "unexpected keyword argument {key:?} (allowed: {allowed:?})"
                )));
            }
        }
    }
    Ok(())
}

/// Register the extension module.
#[pymodule]
fn rcv_db_py(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    m.add("RcvDbError", m.py().get_type::<RcvDbError>())?;
    m.add("NotFound", m.py().get_type::<NotFound>())?;
    m.add("DatabaseError", m.py().get_type::<DatabaseError>())?;
    m.add("ConnectionError", m.py().get_type::<ConnectionError>())?;
    m.add("PoolError", m.py().get_type::<PoolError>())?;
    m.add("InternalError", m.py().get_type::<InternalError>())?;
    m.add("VoterLimitReached", m.py().get_type::<VoterLimitReached>())?;

    m.add_class::<Db>()?;
    m.add_class::<Clear>()?;
    m.add_class::<api::polls::PollUpdate>()?;
    m.add_class::<api::users::UserUpdate>()?;
    api::rows::register(m)?;
    Ok(())
}
