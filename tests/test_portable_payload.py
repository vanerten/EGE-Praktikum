"""Only supported Windows runtime files belong in a portable build."""

import pytest

import build_portable as builder


def test_runtime_excludes_host_tools(tmp_path, monkeypatch):
    class Inspected(Exception):
        pass

    dll = f'python{builder.sys.version_info.major}{builder.sys.version_info.minor}.dll'
    required = {'Lib', 'DLLs', 'python.exe', dll, 'vcruntime140.dll', 'LICENSE.txt'}
    foreign = {'etc', 'share', 'include', 'libs', 'Scripts', 'local.ini', 'data'}

    def inspect(source, destination, *, ignore):
        names = required | foreign
        assert names - set(ignore(source, names)) == required
        assert 'share' not in ignore(source / 'Lib', ['share'])
        raise Inspected

    monkeypatch.setattr(builder.sys, 'platform', 'win32')
    monkeypatch.setattr(builder.shutil, 'copytree', inspect)
    with pytest.raises(Inspected):
        builder.build_portable(tmp_path / 'payload')
