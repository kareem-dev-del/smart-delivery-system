import 'dart:async';
import 'package:shopease_mobile/core/localization/localized_text.dart';
import 'package:shopease_mobile/core/localization/app_translations.dart';

import 'package:flutter/material.dart' hide Text;
import 'package:shopease_mobile/core/dependency_injection/di.dart';
import 'package:shopease_mobile/core/routes/routes.dart';
import 'package:shopease_mobile/core/theme/app_theme.dart';
import 'package:shopease_mobile/core/utils/date_formatter.dart';
import 'package:shopease_mobile/models/customer_notification.dart';
import 'package:shopease_mobile/services/customer_notification_service.dart';

class NotificationsScreen extends StatefulWidget {
  const NotificationsScreen({super.key, this.courierMode = false});

  final bool courierMode;

  @override
  State<NotificationsScreen> createState() => _NotificationsScreenState();
}

class _NotificationsScreenState extends State<NotificationsScreen> {
  late final CustomerNotificationService _service = CustomerNotificationService(
    client: AppBlocProviders.apiClient,
  );
  late Future<List<CustomerNotification>> _notifications =
      _service.getNotifications();
  bool _markingAll = false;
  Timer? _refreshTimer;

  @override
  void initState() {
    super.initState();
    _refreshTimer = Timer.periodic(const Duration(seconds: 30), (_) {
      if (mounted) _refresh().catchError((_) {});
    });
  }

  @override
  void dispose() {
    _refreshTimer?.cancel();
    super.dispose();
  }

  Future<void> _refresh() async {
    final request = _service.getNotifications();
    setState(() => _notifications = request);
    await request;
  }

  Future<void> _markAllRead(List<CustomerNotification> notifications) async {
    if (_markingAll || notifications.every((item) => item.isRead)) return;
    setState(() => _markingAll = true);
    try {
      await _service.markAllRead();
      if (!mounted) return;
      setState(() {
        _notifications = Future.value(
          notifications.map((item) => item.copyWith(isRead: true)).toList(),
        );
      });
    } catch (error) {
      _showMessage('تعذر تحديد الإشعارات كمقروءة. حاول مرة أخرى.');
    } finally {
      if (mounted) setState(() => _markingAll = false);
    }
  }

  Future<void> _openNotification(CustomerNotification notification) async {
    if (!notification.isRead) {
      try {
        await _service.markRead(notification.id);
      } catch (error) {
        _showMessage('تعذر تحديث الإشعار. حاول مرة أخرى.');
        return;
      }
    }
    if (!mounted) return;
    if (!notification.isRead) {
      final current = await _notifications;
      if (mounted) {
        setState(() {
          _notifications = Future.value(
            current
                .map(
                  (item) =>
                      item.id == notification.id
                          ? item.copyWith(isRead: true)
                          : item,
                )
                .toList(),
          );
        });
      }
    }
    final orderId = notification.orderPublicId;
    if (widget.courierMode) {
      _showMessage(
        notification.notificationType == 'courier_assignment_changed'
            ? 'تم نقل الطلب إلى مندوب آخر. افتح صفحة المندوب لتحديث المهام.'
            : 'افتح صفحة المندوب لمراجعة الطلب المعيّن لك.',
      );
      return;
    }
    if (orderId != null && orderId.isNotEmpty && mounted) {
      Navigator.of(context).pushNamed(AppRoutes.trackOrder, arguments: orderId);
    }
  }

  String _notificationTitle(CustomerNotification notification) {
    return switch (notification.notificationType) {
      'order_ready_for_pickup' => 'طلبك جاهز للاستلام',
      'order_pickup_expired' => 'انتهت مهلة استلام الطلب',
      'courier_assigned' =>
        widget.courierMode ? 'تم تعيين طلب جديد لك' : 'تم تعيين مندوب لطلبك',
      'courier_assignment_changed' => 'تم نقل الطلب إلى مندوب آخر',
      'order_courier_picked_up' => 'المندوب استلم طلبك',
      'courier_return_required' => 'مطلوب إرجاع الطلب',
      _ =>
        _containsArabic(notification.title) ? notification.title : 'تحديث جديد',
    };
  }

  String _notificationMessage(CustomerNotification notification) {
    return switch (notification.notificationType) {
      'order_ready_for_pickup' =>
        'طلبك موجود في خزانة الاستلام. افتح التطبيق لعرض رمز QR وموقع الخزانة.',
      'order_pickup_expired' =>
        'انتهت مهلة استلام طلبك. افتح التطبيق لمعرفة الخطوة التالية.',
      'courier_assigned' =>
        widget.courierMode
            ? 'تم إسناد طلب توصيل جديد إليك. افتح صفحة المندوب لمراجعة التفاصيل.'
            : 'يجري تجهيز طلبك للتوصيل إلى خزانة الاستلام.',
      'courier_assignment_changed' =>
        'لم يعد هذا الطلب ضمن مهام التوصيل المسندة إليك.',
      'order_courier_picked_up' =>
        'استلم المندوب طلبك، وهو في طريقه إلى خزانة الاستلام.',
      'courier_return_required' =>
        widget.courierMode
            ? 'يرجى مراجعة تفاصيل الطلب وإعادته إلى الخزانة.'
            : 'يحتاج طلبك إلى الإرجاع للخزانة. افتح التطبيق لمعرفة التفاصيل.',
      _ =>
        _containsArabic(notification.message)
            ? notification.message
            : 'لديك تحديث جديد. افتح التطبيق لمعرفة التفاصيل.',
    };
  }

  bool _containsArabic(String value) =>
      RegExp(r'[\u0600-\u06FF]').hasMatch(value);

  void _showMessage(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text('الإشعارات'),
        actions: [
          IconButton(
            tooltip: 'تحديث الإشعارات'.localized,
            onPressed: _refresh,
            icon: const Icon(Icons.refresh_rounded),
          ),
        ],
      ),
      body: FutureBuilder<List<CustomerNotification>>(
        future: _notifications,
        builder: (context, snapshot) {
          if (snapshot.connectionState == ConnectionState.waiting &&
              !snapshot.hasData) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snapshot.hasError && !snapshot.hasData) {
            return _MessageState(
              icon: Icons.cloud_off_outlined,
              message: 'تعذر تحميل الإشعارات.',
              action: TextButton(
                onPressed: _refresh,
                child: const Text('إعادة المحاولة'),
              ),
            );
          }
          final notifications = snapshot.data ?? const [];
          if (notifications.isEmpty) {
            return RefreshIndicator(
              onRefresh: _refresh,
              child: ListView(
                physics: const AlwaysScrollableScrollPhysics(),
                children: const [
                  SizedBox(height: 150),
                  _MessageState(
                    icon: Icons.notifications_none_rounded,
                    message: 'لا توجد إشعارات جديدة.',
                  ),
                ],
              ),
            );
          }
          final unreadCount =
              notifications.where((item) => !item.isRead).length;
          return RefreshIndicator(
            onRefresh: _refresh,
            child: ListView.separated(
              physics: const AlwaysScrollableScrollPhysics(),
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
              itemCount: notifications.length + (unreadCount > 0 ? 1 : 0),
              separatorBuilder: (_, __) => const SizedBox(height: 10),
              itemBuilder: (context, index) {
                if (unreadCount > 0 && index == 0) {
                  return Align(
                    alignment: Alignment.centerRight,
                    child: TextButton.icon(
                      onPressed:
                          _markingAll
                              ? null
                              : () => _markAllRead(notifications),
                      icon:
                          _markingAll
                              ? const SizedBox.square(
                                dimension: 16,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                ),
                              )
                              : const Icon(Icons.done_all_rounded, size: 18),
                      label: const Text('تحديد الكل كمقروء'),
                    ),
                  );
                }
                final notification =
                    notifications[index - (unreadCount > 0 ? 1 : 0)];
                return _NotificationTile(
                  notification: notification,
                  title: _notificationTitle(notification),
                  message: _notificationMessage(notification),
                  onTap: () => _openNotification(notification),
                );
              },
            ),
          );
        },
      ),
    );
  }
}

class _NotificationTile extends StatelessWidget {
  const _NotificationTile({
    required this.notification,
    required this.title,
    required this.message,
    required this.onTap,
  });

  final CustomerNotification notification;
  final String title;
  final String message;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Material(
      color:
          notification.isRead
              ? colors.card
              : colors.primary.withValues(alpha: 0.06),
      borderRadius: BorderRadius.circular(14),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(14),
        child: Container(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: colors.border),
          ),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(
                notification.notificationType == 'order_ready_for_pickup'
                    ? Icons.inventory_2_outlined
                    : Icons.notifications_active_outlined,
                color: colors.primary,
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      title,
                      style: TextStyle(
                        color: colors.foreground,
                        fontWeight:
                            notification.isRead
                                ? FontWeight.w600
                                : FontWeight.w800,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      message,
                      style: TextStyle(
                        color: colors.mutedForeground,
                        fontSize: 13,
                      ),
                    ),
                    if (notification.createdAt != null) ...[
                      const SizedBox(height: 7),
                      Text(
                        DateFormatter.dateTime(notification.createdAt),
                        style: TextStyle(
                          color: colors.mutedForeground,
                          fontSize: 11,
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              if (!notification.isRead)
                Container(
                  width: 8,
                  height: 8,
                  margin: const EdgeInsets.only(top: 5, left: 8),
                  decoration: BoxDecoration(
                    color: colors.primary,
                    shape: BoxShape.circle,
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class _MessageState extends StatelessWidget {
  const _MessageState({required this.icon, required this.message, this.action});

  final IconData icon;
  final String message;
  final Widget? action;

  @override
  Widget build(BuildContext context) => Center(
    child: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(icon, size: 42, color: context.colors.mutedForeground),
        const SizedBox(height: 12),
        Text(message, style: TextStyle(color: context.colors.mutedForeground)),
        if (action != null) action!,
      ],
    ),
  );
}
