import 'dart:typed_data';

import 'api_client.dart';
import 'models.dart';

String _iso(DateTime d) =>
    '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

/// Typed calls to the endpoints the student/parent app uses. Business rules stay on the server.
class OeApi {
  OeApi(this.client);
  final ApiClient client;

  // ---------- auth ----------
  Future<void> otpRequest(String phone) => client.postPublic('/auth/otp/request', {'phone': phone});

  Future<void> otpVerify(String phone, String code) async {
    final r = (await client.postPublic('/auth/otp/verify', {'phone': phone, 'code': code})) as Json;
    await client.setTokens(r['access_token'] as String, r['refresh_token'] as String?);
    await client.rememberDevice(r);
  }

  /// Students and parents sign in with the phone and a password: the birth date, for a parent the last six digits of
  /// the number, or the password they made themselves (owner, 10–11.12.2026).
  Future<void> portalLogin(String phone, String password) async {
    final r = (await client.postPublic('/auth/portal/login', {'phone': phone, 'password': password})) as Json;
    await client.setTokens(r['access_token'] as String, r['refresh_token'] as String?);
    await client.rememberDevice(r);
  }

  Future<void> changePassword(String oldPassword, String newPassword) =>
      client.post('/auth/password', {'old_password': oldPassword, 'new_password': newPassword});

  Future<AuthMe> authMe() async => AuthMe.fromJson((await client.get('/auth/me')) as Json);
  Future<void> logout() => client.post('/auth/logout');
  Future<void> registerDevice(String platform, String token, String locale) =>
      client.post('/auth/devices', {'platform': platform, 'token': token, 'locale': locale});
  Future<void> unregisterDevice(String token) => client.delete('/auth/devices/${Uri.encodeComponent(token)}');
  Future<List<SessionInfo>> sessions() async => parseList(await client.get('/auth/sessions'), SessionInfo.fromJson);
  Future<void> endSession(int id) => client.delete('/auth/sessions/$id');
  Future<void> endOtherSessions() => client.delete('/auth/sessions');

  // ---------- portal ----------
  Future<PortalMe> portalMe() async => PortalMe.fromJson((await client.get('/portal/me')) as Json);

  Future<List<Lesson>> schedule(int studentId, {DateTime? start, int days = 14}) async => parseList(
      await client.get('/portal/students/$studentId/schedule',
          query: {'start': start == null ? null : _iso(start), 'days': days}),
      Lesson.fromJson);

  /// Open lessons (Speaking Club) of the student's branch.
  Future<List<Lesson>> clubs(int studentId, {DateTime? start, int days = 14}) async => parseList(
      await client.get('/portal/students/$studentId/clubs', query: {'start': start == null ? null : _iso(start), 'days': days}),
      Lesson.fromJson);

  Future<LearningMap> learningMap(int studentId) async =>
      LearningMap.fromJson((await client.get('/portal/students/$studentId/map')) as Json);

  Future<List<NewsItem>> news() async =>
      parseList(((await client.get('/news', query: {'limit': 50})) as Json)['items'], NewsItem.fromJson);

  Future<List<AboutDoc>> about() async => parseList(((await client.get('/about')) as Json)['docs'], AboutDoc.fromJson);

  /// The school's pages in social networks: (kind, url).
  Future<List<(String, String)>> socials() async => [
        for (final x in (((await client.get('/about')) as Json)['socials'] as List? ?? const []))
          if (x is Map && x['kind'] is String && x['url'] is String) (x['kind'] as String, x['url'] as String),
      ];

  /// A freeze asked from the app: the last request, the longest freeze, whether one can be asked now.
  /// «Обратная связь от учителя» (owner, 21.12.2026)
  Future<List<Json>> teacherNotes(int studentId) async =>
      ((await client.get('/portal/students/$studentId/parent-feedback')) as List).cast<Json>();
  Future<Json> freezeState(int studentId) async => (await client.get('/portal/students/$studentId/freeze-request')) as Json;
  Future<Json> freezeAsk(int studentId, DateTime from, DateTime to, String reason) async =>
      (await client.post('/portal/students/$studentId/freeze-request', {'starts_on': _iso(from), 'ends_on': _iso(to), 'reason': reason})) as Json;

  Future<Attendance> attendance(int studentId) async =>
      Attendance.fromJson((await client.get('/portal/students/$studentId/attendance')) as Json);

  Future<List<Homework>> homework(int studentId) async =>
      parseList(await client.get('/portal/students/$studentId/homework'), Homework.fromJson);

  Future<VocabTopic> vocab(int studentId, int homeworkId, int topicId) async =>
      VocabTopic.fromJson(await client.get('/portal/students/$studentId/homework/$homeworkId/vocab/$topicId') as Json);

  Future<List<VocabQuestion>> vocabStart(int studentId, int homeworkId, int topicId) async => parseList(
      (await client.post('/portal/homework/$homeworkId/vocab/$topicId/start', {'student_id': studentId}) as Json)['questions'],
      VocabQuestion.fromJson);

  Future<Json> vocabFinish(int studentId, int homeworkId, int topicId, List<int?> answers) async =>
      await client.post('/portal/homework/$homeworkId/vocab/$topicId/finish', {'student_id': studentId, 'answers': answers}) as Json;

  Future<void> submitHomework(int homeworkId, int studentId, {String? answer, String? fileKey}) =>
      client.post('/portal/homework/$homeworkId/submit', {'student_id': studentId, 'answer': answer, 'file_key': fileKey});

  Future<Payments> payments(int studentId) async =>
      Payments.fromJson((await client.get('/portal/students/$studentId/payments')) as Json);

  /// Kaspi does not tell the school who paid (owner, 15.12.2026): before Kaspi opens the branch gets a task with who pays for
  /// whom and how much; returns the branch's Kaspi Pay link.
  Future<String> kaspiStart(int studentId, int amount) async =>
      ((await client.post('/portal/students/$studentId/kaspi-pay', {'amount': amount})) as Json)['pay_url'] as String;

  /// A Kaspi payment opened in the last day and not yet confirmed: (id, amount), or null.
  Future<(int, int)?> kaspiPending(int studentId) async {
    final p = ((await client.get('/portal/students/$studentId/kaspi-pay')) as Json)['pending'];
    return p is Map && p['id'] is int && p['amount'] is int ? (p['id'] as int, p['amount'] as int) : null;
  }

  /// «Вы оплатили?» — yes sends it to the branch admins to check, no closes it.
  Future<void> kaspiAnswer(int id, bool paid) => client.post('/portal/kaspi-pay/$id/answer', {'paid': paid});

  Future<StudentBooks> books(int studentId) async =>
      StudentBooks.fromJson((await client.get('/students/$studentId/books')) as Json);

  Future<List<TestResult>> tests(int studentId) async =>
      parseList(await client.get('/portal/students/$studentId/tests'), TestResult.fromJson);

  Future<void> rateLesson(int lessonId, int studentId, int stars) =>
      client.post('/portal/lessons/$lessonId/rate', {'student_id': studentId, 'stars': stars});

  // ---------- chats ----------
  Future<List<Chat>> chats() async => parseList(await client.get('/chats'), Chat.fromJson);
  Future<List<ChatUser>> contacts({String? q}) async =>
      parseList(await client.get('/chats/contacts', query: {'q': q}), ChatUser.fromJson);
  Future<Chat> openDirect(int userId) async => Chat.fromJson((await client.post('/chats/direct', {'user_id': userId})) as Json);
  Future<List<ChatMessage>> messages(int chatId, {int? beforeId, int? afterId}) async => parseList(
      await client.get('/chats/$chatId/messages', query: {'before_id': beforeId, 'after_id': afterId}),
      ChatMessage.fromJson);
  Future<ChatMessage> send(int chatId, {String? text, String? fileKey, String? fileName, String kind = 'text'}) async =>
      ChatMessage.fromJson((await client.post('/chats/$chatId/messages',
          {'text': text, 'file_key': fileKey, 'file_name': fileName, 'kind': kind})) as Json);
  Future<void> markRead(int chatId) => client.post('/chats/$chatId/read');
  Future<List<ChatMessage>> pinned(int chatId) async =>
      parseList(await client.get('/chats/$chatId/pinned'), ChatMessage.fromJson);
  Future<void> hideMessage(int messageId) => client.delete('/chat-messages/$messageId');

  /// People I blocked: their messages are not shown to me, a direct chat with them is closed (App Store guideline 1.2).
  Future<List<ChatUser>> blocks() async => parseList(await client.get('/chats/blocks'), ChatUser.fromJson);
  Future<void> block(int userId) => client.post('/chats/blocks', {'user_id': userId});
  Future<void> unblock(int userId) => client.delete('/chats/blocks/$userId');

  Future<UploadedFile> upload(Uint8List bytes, String name, String contentType) async =>
      UploadedFile.fromJson(await client.upload(bytes, name, contentType));

  // ---------- notifications ----------
  Future<(int, List<Notice>)> notifications() async {
    final r = (await client.get('/notifications', query: {'limit': 50})) as Json;
    return ((r['unread'] as num?)?.toInt() ?? 0, parseList(r['items'], Notice.fromJson));
  }

  Future<void> readAllNotifications() => client.post('/notifications/read-all');
  Future<Json> counters() async => (await client.get('/counters')) as Json;
  Future<String> wsTicket() async => ((await client.post('/ws/ticket')) as Json)['ticket'] as String;

  // ---------- coins & shop ----------
  Future<CoinHistory> coins(int studentId) async =>
      CoinHistory.fromJson((await client.get('/students/$studentId/coins')) as Json);
  Future<List<LeaderRow>> leaderboard({int? groupId, int? branchId}) async => parseList(
      await client.get('/coins/top', query: {'group_id': groupId, 'branch_id': branchId, 'limit': 20}),
      LeaderRow.fromJson);
  Future<List<ShopItem>> shopItems(int branchId) async =>
      parseList(await client.get('/shop/items', query: {'branch_id': branchId}), ShopItem.fromJson);
  Future<int> order(int studentId, int itemId) async =>
      (((await client.post('/shop/orders', {'student_id': studentId, 'item_id': itemId})) as Json)['balance'] as num)
          .toInt();
  Future<List<ShopOrder>> orders(int studentId) async =>
      parseList(await client.get('/shop/orders', query: {'student_id': studentId}), ShopOrder.fromJson);
  Future<void> cancelOrder(int orderId) => client.post('/shop/orders/$orderId/status', {'status': 'cancelled'});

  // ---------- games & class quiz ----------
  Future<Json> gamesHub(int studentId) async => (await client.get('/portal/games/$studentId')) as Json;
  Future<Json> gameStart(int studentId, String game) async =>
      (await client.post('/portal/games/$studentId/rounds', {'game': game})) as Json;
  Future<Json> gameCheck(int roundId, Json body) async =>
      (await client.post('/portal/games/rounds/$roundId/check', body)) as Json;
  Future<Json> gameFinish(int roundId) async => (await client.post('/portal/games/rounds/$roundId/finish')) as Json;
  Future<int> quizJoin(int studentId, String code) async =>
      (((await client.post('/portal/quiz/join', {'student_id': studentId, 'code': code})) as Json)['game_id'] as num).toInt();
  Future<Json> quizState(int gameId, int studentId) async =>
      (await client.get('/portal/quiz/games/$gameId', query: {'student_id': studentId})) as Json;
  Future<void> quizAnswer(int gameId, int studentId, int choice) =>
      client.post('/portal/quiz/games/$gameId/answer', {'student_id': studentId, 'choice': choice});

  // ---------- compliance ----------
  /// null when the school hasn't published this document yet (404).
  Future<DocVersion?> document(String kind) async {
    try {
      return DocVersion.fromJson((await client.get('/documents/$kind')) as Json);
    } on ApiException catch (e) {
      if (e.status == 404) return null;
      rethrow;
    }
  }

  Future<String> acceptDocument(int documentId, {int? studentId}) async =>
      ((await client.post('/consents', {'document_id': documentId, 'student_id': studentId})) as Json)['version'] as String;
  Future<List<MyConsent>> myConsents() async => parseList(await client.get('/consents/my'), MyConsent.fromJson);
  Future<void> revokeConsent(int id) => client.post('/consents/$id/revoke');

  Future<List<Complaint>> myComplaints() async => parseList(await client.get('/complaints/my'), Complaint.fromJson);
  Future<Complaint> fileComplaint({required String subject, required String body, int? againstUserId}) async =>
      Complaint.fromJson((await client.post('/complaints',
          {'subject': subject, 'body': body, 'against_user_id': againstUserId})) as Json);
  Future<Complaint> appeal(int id) async =>
      Complaint.fromJson((await client.post('/complaints/$id', {'action': 'appeal'})) as Json);
}
