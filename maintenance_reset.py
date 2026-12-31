"""离线备份并清空业务记录与截图，不改变页面、代码和数据库结构。"""
import argparse
import hashlib
import json
import shutil
import socket
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def reset_business_data(database, backup_root):
    database, backup_root = Path(database).resolve(), Path(backup_root).resolve()
    if not database.is_file():
        raise RuntimeError('数据库不存在，未执行清理')
    evidence = (database.parent / 'ui-evidence').resolve()
    if evidence.parent != database.parent or evidence == database.parent:
        raise RuntimeError('截图目录不在数据库目录内，未执行清理')
    # 备份必须在待清理目录以外，防止备份自身被移除。
    if backup_root == evidence or evidence in backup_root.parents:
        raise RuntimeError('备份目录不能位于截图目录内')
    backup = backup_root / ('data-reset-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    backup.mkdir(parents=True, exist_ok=False)
    with closing(sqlite3.connect(database)) as source, closing(sqlite3.connect(backup / 'platform.db')) as target:
        counts = dict(source.execute('SELECT collection, COUNT(*) FROM records GROUP BY collection'))
        source.backup(target)
        if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise RuntimeError('备份完整性检查失败，原数据未清理')
    screenshot_hashes = {}
    if evidence.exists():
        shutil.copytree(evidence, backup / 'ui-evidence')
        for file in evidence.rglob('*'):
            if file.is_file():
                relative = file.relative_to(evidence)
                digest = hashlib.sha256(file.read_bytes()).hexdigest()
                if hashlib.sha256((backup / 'ui-evidence' / relative).read_bytes()).hexdigest() != digest:
                    raise RuntimeError('截图备份校验失败，原数据未清理')
                screenshot_hashes[str(relative)] = digest
    manifest = {'backup': str(backup), 'database': str(database), 'removed_records': counts,
                'screenshot_hashes': screenshot_hashes}
    (backup / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    with closing(sqlite3.connect(database)) as db:
        db.execute('DELETE FROM records')
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='record_counters'").fetchone():
            db.execute('DELETE FROM record_counters')
        db.commit()
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        db.execute('VACUUM')
        if db.execute('SELECT COUNT(*) FROM records').fetchone()[0] != 0:
            raise RuntimeError('清空后仍有记录，请检查是否有其他进程写入')
    # evidence 已解析且确认是 database.parent 下的固定目录。
    if evidence.exists():
        shutil.rmtree(evidence)
    evidence.mkdir(exist_ok=True)
    manifest['remaining_records'] = 0
    manifest['remaining_screenshots'] = 0
    (backup / 'result.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return manifest


def main():
    parser = argparse.ArgumentParser(description='关闭本地服务后，备份并清空全部业务数据')
    parser.add_argument('--confirm', required=True, choices=['清空业务数据'])
    args = parser.parse_args()
    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex(('127.0.0.1', 8765)) == 0:
            parser.exit(1, '请先关闭 8765 服务，再执行离线清理。\n')
    result = reset_business_data(ROOT / 'data' / 'platform.db', ROOT / 'artifacts')
    (ROOT / 'artifacts' / 'data-reset-latest-backup.txt').write_text(result['backup'], encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
