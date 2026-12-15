// The Python module vth.community_kimnt93.demo_cpp._native, on the stable ABI of Python 3.11 (the
// limited C API: the same binary loads in every Python from 3.11).
#ifndef Py_LIMITED_API
#define Py_LIMITED_API 0x030B0000
#endif
#define PY_SSIZE_T_CLEAN
#include <Python.h>

#include "bars.hpp"

namespace {

PyObject* valid_bar(PyObject* /*module*/, PyObject* args) {
    double open = 0.0;
    double high = 0.0;
    double low = 0.0;
    double close = 0.0;
    double volume = 0.0;
    if (!PyArg_ParseTuple(args, "ddddd", &open, &high, &low, &close, &volume)) {
        return nullptr;
    }
    return PyBool_FromLong(demo_cpp::valid_bar(open, high, low, close, volume) ? 1 : 0);
}

PyMethodDef methods[] = {
    {"valid_bar", valid_bar, METH_VARARGS,
     "valid_bar(open, high, low, close, volume) -> bool: whether one bar is well formed."},
    {nullptr, nullptr, 0, nullptr},
};

PyModuleDef module = {
    PyModuleDef_HEAD_INIT, "_native", "The C++ half of kimnt93-demo-cpp.", -1, methods,
    nullptr,               nullptr,   nullptr,                             nullptr,
};

}  // namespace

PyMODINIT_FUNC PyInit__native(void) { return PyModule_Create(&module); }
