/// Use Own_LocalDB from Flutter or Dart.
///
/// ```dart
/// final db = XdbClient(url: 'http://10.0.2.2:8000', apiKey: 'xdb_...', database: 'shop');
/// final users = await db.table('users').where('city = ?', ['Chennai']).orderBy(['-id']).limit(10).get();
/// await db.table('users').insert({'name': 'Anu', 'city': 'Madurai'});
/// await db.table('users').where('id = ?', [1]).update({'city': 'Salem'});
/// await db.table('users').where('id = ?', [1]).remove();
/// ```
///
/// Android emulator: the computer is 10.0.2.2, not 127.0.0.1. See the README for real phones.
library xdb_client;

import 'dart:convert';

import 'package:http/http.dart' as http;

/// Thrown for every problem. [status] is the HTTP status, or 0 when the server could not be reached.
class XdbException implements Exception {
  final String message;
  final int status;
  XdbException(this.message, [this.status = 0]);

  @override
  String toString() => 'XdbException($status): $message';
}

/// Replaces each `?` (outside quotes) with an escaped value, so text like O'Brien is safe.
String formatCondition(String condition, [List<Object?> params = const []]) {
  final out = StringBuffer();
  var used = 0;
  var quoted = false;
  for (final ch in condition.split('')) {
    if (ch == "'") quoted = !quoted;
    if (ch == '?' && !quoted) {
      if (used >= params.length) throw XdbException('Not enough values for the ? placeholders.');
      out.write(_literal(params[used++]));
    } else {
      out.write(ch);
    }
  }
  if (used != params.length) throw XdbException('More values than ? placeholders.');
  return out.toString();
}

String _literal(Object? v) {
  if (v == null) return 'null';
  if (v is bool) return v ? '1' : '0';
  if (v is num) {
    if (v is double && (v.isNaN || v.isInfinite)) throw XdbException('Numbers must be finite.');
    return v.toString();
  }
  if (v is String) return "'${v.replaceAll("'", "''")}'";
  throw XdbException('Only text, numbers, booleans and null can be used as values.');
}

class XdbRows {
  final List<Map<String, dynamic>> rows;
  final List<String> columns;
  final int total; // rows matching the condition, ignoring limit/offset
  final int count; // rows in this page
  XdbRows(this.rows, this.columns, this.total, this.count);
}

class XdbClient {
  final String url;
  final String? apiKey;
  String? token;
  final String? database;
  final http.Client _http;

  XdbClient({String url = 'http://127.0.0.1:8000', this.apiKey, this.token, this.database, http.Client? httpClient})
      : url = url.replaceAll(RegExp(r'/+$'), ''),
        _http = httpClient ?? http.Client();

  /// Log in with a username and password (or use [apiKey] instead).
  Future<Map<String, dynamic>> login(String username, String password) async {
    final d = await request('POST', '/login', body: {'username': username, 'password': password}, auth: false);
    token = d['token'] as String;
    return {'username': d['username'], 'role': d['role']};
  }

  void logout() => token = null;

  Future<dynamic> request(String method, String path,
      {Map<String, Object?>? query, Object? body, bool auth = true}) async {
    final headers = <String, String>{'Content-Type': 'application/json'};
    if (auth) {
      if (apiKey != null) {
        headers['X-API-Key'] = apiKey!;
      } else if (token != null) {
        headers['Authorization'] = 'Bearer $token';
      }
    }
    final params = <String, String>{};
    query?.forEach((k, v) {
      if (v != null && v.toString().isNotEmpty) params[k] = v.toString();
    });
    final uri = Uri.parse(url + path).replace(queryParameters: params.isEmpty ? null : params);
    http.Response res;
    try {
      final req = http.Request(method, uri)..headers.addAll(headers);
      if (body != null) req.body = jsonEncode(body);
      res = await http.Response.fromStream(await _http.send(req));
    } catch (_) {
      throw XdbException('Could not reach the database server at $url. Is "python main.py" running?');
    }
    dynamic data;
    try {
      data = jsonDecode(utf8.decode(res.bodyBytes));
    } catch (_) {
      data = null;
    }
    if (res.statusCode < 200 || res.statusCode >= 300) {
      final detail = data is Map ? data['detail'] : null;
      throw XdbException(detail is String ? detail : 'Request failed (${res.statusCode})', res.statusCode);
    }
    return data;
  }

  String _db(String? name) {
    final n = name ?? database;
    if (n == null || n.isEmpty) throw XdbException('No database chosen. Pass database: "name" to XdbClient or to the call.');
    return Uri.encodeComponent(n);
  }

  Future<List<dynamic>> databases({String? mode}) async =>
      (await request('GET', '/api/databases', query: {'mode': mode})) as List<dynamic>;

  Future<dynamic> createDatabase(String name) => request('POST', '/api/databases', body: {'name': name});

  Future<dynamic> deleteDatabase(String name) => request('DELETE', '/api/databases/${Uri.encodeComponent(name)}');

  Future<dynamic> tables({String? database}) => request('GET', '/api/db/${_db(database)}/tables');

  /// Run any data command. A single SELECT also returns `columns` and `rows`.
  Future<Map<String, dynamic>> execute(String command, {String? database}) async =>
      (await request('POST', '/api/db/${_db(database)}/execute', body: {'command': command})) as Map<String, dynamic>;

  XdbTable table(String name, {String? database}) => XdbTable._(this, name, database ?? this.database);
}

class XdbTable {
  final XdbClient _client;
  final String name;
  final String? _database;
  final String? _where;
  final String? _order;
  final String? _columns;
  final int? _limit;
  final int? _offset;

  XdbTable._(this._client, this.name, this._database, [this._where, this._order, this._columns, this._limit, this._offset]);

  XdbTable _copy({String? where, String? order, String? columns, int? limit, int? offset}) => XdbTable._(
      _client, name, _database, where ?? _where, order ?? _order, columns ?? _columns, limit ?? _limit, offset ?? _offset);

  String get _path => '/api/db/${_client._db(_database)}/tables/${Uri.encodeComponent(name)}';

  /// where('age > ? and city = ?', [18, 'Chennai']). Several where() calls are combined with AND.
  XdbTable where(String condition, [List<Object?> params = const []]) {
    final part = '(${formatCondition(condition, params)})';
    return _copy(where: _where == null ? part : '$_where and $part');
  }

  /// orderBy(['-age', 'name']) -> age descending, then name
  XdbTable orderBy(List<String> cols) => _copy(order: cols.join(','));
  XdbTable select(List<String> cols) => _copy(columns: cols.join(','));
  XdbTable limit(int n) => _copy(limit: n);
  XdbTable offset(int n) => _copy(offset: n);

  Future<XdbRows> get() async {
    final d = await _client.request('GET', '$_path/rows',
        query: {'where': _where, 'order': _order, 'columns': _columns, 'limit': _limit, 'offset': _offset}) as Map;
    return XdbRows(
      (d['rows'] as List).map((r) => Map<String, dynamic>.from(r as Map)).toList(),
      (d['columns'] as List).map((c) => c.toString()).toList(),
      d['total'] as int,
      d['count'] as int,
    );
  }

  Future<Map<String, dynamic>?> first() async {
    final d = await limit(1).get();
    return d.rows.isEmpty ? null : d.rows.first;
  }

  Future<int> count() async => (await limit(1).get()).total;

  Future<dynamic> schema() => _client.request('GET', _path);

  /// Find rows by similarity of a text column (index it first with [semanticIndex]).
  /// Returns the server's answer: `results` (each with `score` and `row`), `model`, `unindexed`, ...
  Future<Map<String, dynamic>> search(String column, String text, {int limit = 5}) async =>
      Map<String, dynamic>.from(await _client.request('GET', '$_path/search',
          query: {'column': column, 'q': text, 'limit': limit}) as Map);

  /// Build or refresh the search index of a text column. Run again after adding rows. Needs write access.
  Future<Map<String, dynamic>> semanticIndex(String column) async =>
      Map<String, dynamic>.from(await _client.request('POST', '$_path/semantic-index', body: {'column': column}) as Map);

  Future<dynamic> insert(Map<String, Object?> row) => _client.request('POST', '$_path/rows', body: {'values': row});

  Future<dynamic> insertAll(List<Map<String, Object?>> rows) => _client.request('POST', '$_path/rows', body: {'rows': rows});

  /// Needs where() first, so nothing is changed by accident.
  Future<dynamic> update(Map<String, Object?> set) async {
    _needWhere('update');
    return _client.request('PATCH', '$_path/rows', query: {'where': _where}, body: {'set': set});
  }

  /// Needs where() first. To empty a whole table use execute('exclude from table').
  Future<dynamic> remove() async {
    _needWhere('remove');
    return _client.request('DELETE', '$_path/rows', query: {'where': _where});
  }

  void _needWhere(String what) {
    if (_where == null) throw XdbException('$what() needs a where() condition first, so nothing is changed by accident.');
  }
}
