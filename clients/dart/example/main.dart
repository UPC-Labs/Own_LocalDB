import 'package:xdb_client/xdb_client.dart';

Future<void> main() async {
  // Android emulator: http://10.0.2.2:8000   |   desktop / web / iOS simulator: http://127.0.0.1:8000
  final db = XdbClient(url: 'http://127.0.0.1:8000', apiKey: 'xdb_PASTE_YOUR_PROJECT_KEY', database: 'demo');

  await db.table('users').insert({'name': 'Anu', 'city': 'Madurai'});
  final result = await db.table('users').where('city = ?', ['Madurai']).orderBy(['-id']).limit(10).get();
  for (final row in result.rows) {
    print('${row['id']}  ${row['name']}');
  }
  print('${result.total} matching rows');

  try {
    await db.table('users').remove(); // refused: needs where()
  } on XdbException catch (e) {
    print(e.message);
  }
}
