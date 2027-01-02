import '../api/json.dart';

/// The signed-in user as `GET /auth/me` describes them. The app follows `status` and `next_step` and never works them
/// out itself.
extension type const Me(Json json) {
  String get id => json.str('id');
  String get email => json.str('email');
  String get fullName => json.str('full_name');
  String get role => json.str('role');
  String get status => json.str('status');
  String? get nextStep => json.strOrNull('next_step');
  bool get hasPassword => json.boolean('has_password');

  bool get isActive => status == 'active';
  bool get isFounder => role == 'founder';
  bool get isInvestor => role == 'investor';
  bool get isParty => isFounder || isInvestor;
}
