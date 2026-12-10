import 'dart:async';
import 'package:shopease_mobile/core/localization/localized_text.dart';
import 'package:shopease_mobile/core/localization/app_translations.dart';

import 'package:flutter/material.dart' hide Text;
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:flutter/services.dart';
import 'package:geolocator/geolocator.dart';
import 'package:shopease_mobile/core/routes/routes.dart';
import 'package:shopease_mobile/core/theme/app_theme.dart';
import 'package:shopease_mobile/core/utils/date_formatter.dart';
import 'package:shopease_mobile/core/network/api_error.dart';
import 'package:shopease_mobile/core/dependency_injection/di.dart';
import 'package:shopease_mobile/cubits/auth/auth_cubit.dart';
import 'package:shopease_mobile/models/courier_order.dart';
import 'package:shopease_mobile/models/app_user.dart';
import 'package:shopease_mobile/models/order_tracking.dart';
import 'package:shopease_mobile/services/courier_service.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:qr_flutter/qr_flutter.dart';

class CourierHomeScreen extends StatefulWidget {
  const CourierHomeScreen({super.key, required this.service});

  final CourierService service;

  @override
  State<CourierHomeScreen> createState() => _CourierHomeScreenState();
}

class _CourierHomeScreenState extends State<CourierHomeScreen>
    with WidgetsBindingObserver {
  List<CourierOrder> _assignments = const [];
  List<CourierOrder> _returns = const [];
  bool _isOnShift = false;
  bool _shiftLoaded = false;
  String? _shiftError;
  String? _returnsError;
  bool _isLoading = true;
  bool _isUpdatingShift = false;
  bool _isAppResumed = true;
  String? _error;
  Timer? _refreshTimer;
  Timer? _locationTimer;
  Timer? _notificationTimer;
  bool _loadInProgress = false;
  bool _locationUploadInProgress = false;
  int _unreadNotificationCount = 0;
  DateTime? _lastLocationAttempt;
  String? _locationError;
  bool _locationPermissionPermanentlyDenied = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _load();
    _refreshTimer = Timer.periodic(const Duration(seconds: 15), (_) {
      if (_isAppResumed &&
          mounted &&
          (ModalRoute.of(context)?.isCurrent ?? true) &&
          !_loadInProgress) {
        _load(silent: true);
      }
    });
    _locationTimer = Timer.periodic(const Duration(seconds: 90), (_) {
      if (_isAppResumed &&
          mounted &&
          (ModalRoute.of(context)?.isCurrent ?? true) &&
          _isOnShift) {
        _sendCourierLocation();
      }
    });
    unawaited(_refreshUnreadNotifications());
    _notificationTimer = Timer.periodic(const Duration(seconds: 45), (_) {
      if (_isAppResumed &&
          mounted &&
          (ModalRoute.of(context)?.isCurrent ?? true)) {
        unawaited(_refreshUnreadNotifications());
      }
    });
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _isAppResumed = state == AppLifecycleState.resumed;
    if (_isAppResumed &&
        mounted &&
        (ModalRoute.of(context)?.isCurrent ?? true) &&
        !_loadInProgress) {
      unawaited(_load(silent: true));
      unawaited(_refreshUnreadNotifications());
    }
  }

  Future<void> _load({bool silent = false}) async {
    if (_loadInProgress) return;
    _loadInProgress = true;
    if (!silent) {
      setState(() {
        _isLoading = true;
        _error = null;
      });
    }
    Object? assignmentError;
    await Future.wait<void>([
      widget.service.getAssignments().then((assignments) {
        if (mounted) {
          setState(() {
            _assignments = assignments;
            _error = null;
          });
        }
      }).catchError((Object error) {
        assignmentError = error;
      }),
      widget.service.getReturns().then((returns) {
        if (mounted) {
          setState(() {
            _returns = returns;
            _returnsError = null;
          });
        }
      }).catchError((Object error) {
        if (mounted) {
          setState(() => _returnsError =
              error.toString().replaceFirst('Exception: ', ''));
        }
      }),
      widget.service.getIsOnShift().then((isOnShift) {
        if (mounted) {
          setState(() {
            _isOnShift = isOnShift;
            _shiftLoaded = true;
            _shiftError = null;
          });
        }
      }).catchError((Object error) {
        if (mounted) {
          setState(() {
            _shiftLoaded = true;
            _shiftError = error.toString().replaceFirst('Exception: ', '');
          });
        }
      }),
    ]);
    if (mounted) {
      setState(() {
        _isLoading = false;
        if (assignmentError != null && _assignments.isEmpty) {
          _error = assignmentError.toString().replaceFirst('Exception: ', '');
        } else if (assignmentError == null) {
          _error = null;
        }
      });
      if (_isOnShift &&
          (_lastLocationAttempt == null ||
              DateTime.now().difference(_lastLocationAttempt!) >=
                  const Duration(seconds: 90))) {
        unawaited(_sendCourierLocation());
      }
    }
    if (!mounted) {
      _loadInProgress = false;
      return;
    }
    _loadInProgress = false;
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _refreshTimer?.cancel();
    _locationTimer?.cancel();
    _notificationTimer?.cancel();
    super.dispose();
  }

  Future<void> _refreshUnreadNotifications() async {
    try {
      final count = await widget.service.getUnreadNotificationCount();
      if (mounted && count != _unreadNotificationCount) {
        setState(() => _unreadNotificationCount = count);
      }
    } catch (_) {
      // Keep the last count if the network is temporarily unavailable.
    }
  }

  Future<void> _openNotifications() async {
    await Navigator.of(
      context,
    ).pushNamed(AppRoutes.notifications, arguments: true);
    if (mounted) await _refreshUnreadNotifications();
  }

  Future<void> _changeShift() async {
    if (_isOnShift && (_assignments.isNotEmpty || _returns.isNotEmpty)) {
      _showMessage(
        'Finish or reassign your active orders before ending your shift.',
      );
      return;
    }
    setState(() => _isUpdatingShift = true);
    try {
      if (!_isOnShift) {
        final pushRegistered = await AppBlocProviders
            .pushNotificationService
            .registerCurrentDevice();
        if (!mounted) return;
        if (!pushRegistered) {
          _showMessage(
            'فعّل إشعارات SmartDrop واتصل بالإنترنت قبل بدء الشفت لاستقبال الطلبات.',
          );
          return;
        }
      }
      final nextShift = await widget.service.setShift(!_isOnShift);
      if (!mounted) return;
      setState(() {
        _isOnShift = nextShift;
        _shiftLoaded = true;
        _shiftError = null;
      });
      if (!nextShift) {
        setState(() {
          _locationError = null;
          _locationPermissionPermanentlyDenied = false;
        });
      }
      _showMessage(
        nextShift
            ? 'Your shift has started.'
            : 'Your shift has ended. Your saved location was cleared.',
      );
      if (nextShift) {
        // Starting the shift is complete once the server accepts it. GPS can
        // be slow or unavailable in an emulator, so share location in the
        // background without keeping the shift button in its loading state.
        unawaited(_sendCourierLocation(showPermissionMessage: true));
      }
    } catch (error) {
      if (!mounted) return;
      _showMessage(error.toString().replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => _isUpdatingShift = false);
    }
  }

  Future<void> _sendCourierLocation({
    bool showPermissionMessage = false,
  }) async {
    if (_locationUploadInProgress || !_isOnShift) return;
    _locationUploadInProgress = true;
    if (mounted) setState(() {});
    _lastLocationAttempt = DateTime.now();
    try {
      if (!await Geolocator.isLocationServiceEnabled()) {
        if (mounted) {
          setState(() {
            _locationError = 'Location is turned off on this phone.';
            _locationPermissionPermanentlyDenied = false;
          });
        }
        if (showPermissionMessage && mounted) {
          _showMessage(
            'Enable location services to help assign nearby orders.',
          );
        }
        return;
      }
      var permission = await Geolocator.checkPermission();
      if (permission == LocationPermission.denied) {
        permission = await Geolocator.requestPermission();
      }
      if (permission == LocationPermission.denied ||
          permission == LocationPermission.deniedForever) {
        if (mounted) {
          setState(() {
            _locationError =
                permission == LocationPermission.deniedForever
                    ? 'Location permission is blocked. Open app settings and allow precise location.'
                    : 'Allow location access while using the app to share your location.';
            _locationPermissionPermanentlyDenied =
                permission == LocationPermission.deniedForever;
          });
        }
        if (showPermissionMessage && mounted) {
          _showMessage(
            'Location permission is needed for nearest-courier assignment. You can still receive manually assigned orders.',
          );
        }
        return;
      }
      final lastKnown = await Geolocator.getLastKnownPosition();
      final recentCutoff = DateTime.now().subtract(const Duration(minutes: 5));
      final position =
          lastKnown != null && lastKnown.timestamp.isAfter(recentCutoff)
              ? lastKnown
              : await Geolocator.getCurrentPosition(
                locationSettings: const LocationSettings(
                  accuracy: LocationAccuracy.low,
                  timeLimit: Duration(seconds: 5),
                ),
              );
      await widget.service.updateLocation(
        latitude: position.latitude,
        longitude: position.longitude,
      );
      if (mounted) {
        setState(() {
          _locationError = null;
          _locationPermissionPermanentlyDenied = false;
        });
      }
      if (showPermissionMessage && mounted) {
        _showMessage(
          'Location shared successfully. Auto-assignment can use it now.',
        );
      }
    } catch (error) {
      final message = _locationErrorMessage(error);
      if (mounted) {
        setState(() {
          _locationError = message;
          _locationPermissionPermanentlyDenied = false;
        });
      }
      if (showPermissionMessage && mounted) {
        _showMessage(message);
      }
    } finally {
      _locationUploadInProgress = false;
      if (mounted) setState(() {});
    }
  }

  String _locationErrorMessage(Object error) {
    if (error is TimeoutException) {
      return 'GPS did not respond in time. Turn on Location and try again outdoors.';
    }
    if (error is PlatformException) {
      return 'Android location error: ${error.message ?? error.code}';
    }
    if (error is ApiException) return error.message;
    return error.toString().replaceFirst('Exception: ', '');
  }

  Future<void> _retryLocationSharing() async {
    _lastLocationAttempt = null;
    await _sendCourierLocation(showPermissionMessage: true);
  }

  Future<void> _openLocationSettings() async {
    final opened = await Geolocator.openAppSettings();
    if (!opened && mounted) {
      _showMessage(
        'Open Android Settings, then allow ShopEase to use precise location.',
      );
    }
  }

  Future<void> _logout() async {
    await context.read<AuthCubit>().logout();
    if (!mounted) return;
    Navigator.of(
      context,
    ).pushNamedAndRemoveUntil(AppRoutes.login, (_) => false);
  }

  void _showMessage(String message) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

  void _showOrderDetails(CourierOrder order, {required bool isReturn}) {
    showModalBottomSheet<void>(
      context: context,
      useSafeArea: true,
      isScrollControlled: true,
      builder:
          (context) => _CourierOrderDetailsSheet(
            order: order,
            isReturn: isReturn,
            onCopyAddress: _copyLockerAddress,
            onOpenDirections: _openDirections,
            onAdvance: _advanceDelivery,
            service: widget.service,
          ),
    );
  }

  Future<bool> _advanceDelivery(String orderId, String action) async {
    try {
      await widget.service.updateDeliveryProgress(
        orderId: orderId,
        action: action,
      );
      if (!mounted) return false;
      Navigator.of(context).pop();
      await _load(silent: true);
      _showMessage(
        action == 'picked_up'
            ? 'Pickup confirmed. The customer can see the update.'
            : 'Delivery confirmed. The order is ready for pickup.',
      );
      return true;
    } catch (error) {
      if (mounted) {
        _showMessage(error.toString().replaceFirst('Exception: ', ''));
      }
      return false;
    }
  }

  Future<void> _copyLockerAddress(String address) async {
    await Clipboard.setData(ClipboardData(text: address));
    if (mounted) _showMessage('Locker address copied.');
  }

  Future<void> _openDirections(CourierOrder order) async {
    final destination =
        order.lockerLatitude != null && order.lockerLongitude != null
            ? '${order.lockerLatitude},${order.lockerLongitude}'
            : [order.lockerAddress, order.lockerName, order.lockerCode]
                .whereType<String>()
                .where((part) => part.trim().isNotEmpty)
                .join(', ');
    if (destination.isEmpty) {
      _showMessage('No locker destination is available for this order.');
      return;
    }
    final waypoints = order.pickupStops
        .map((stop) {
          if (stop.latitude != null && stop.longitude != null) {
            return '${stop.latitude},${stop.longitude}';
          }
          return [
            stop.address,
            stop.name,
          ].where((part) => part.trim().isNotEmpty).join(', ');
        })
        .where((part) => part.isNotEmpty)
        .join('|');
    final directions = <String, String>{
      'api': '1',
      'destination': destination,
      'travelmode': 'driving',
    };
    if (waypoints.isNotEmpty) directions['waypoints'] = waypoints;
    final uri = Uri.https('www.google.com', '/maps/dir/', {...directions});
    try {
      final opened = await launchUrl(uri, mode: LaunchMode.externalApplication);
      if (!opened && mounted) {
        _showMessage('Could not open directions on this device.');
      }
    } catch (_) {
      if (mounted) _showMessage('Could not open directions on this device.');
    }
  }

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final user = context.select<AuthCubit, AppUser?>(
      (cubit) => cubit.state.user,
    );
    final displayName = user?.name.trim();

    return Scaffold(
      backgroundColor: colors.background,
      appBar: AppBar(
        title: const Text('Courier hub'),
        actions: [
          IconButton(
            tooltip: 'Notifications'.localized,
            onPressed: _openNotifications,
            icon:
                _unreadNotificationCount == 0
                    ? const Icon(Icons.notifications_outlined)
                    : Badge(
                      label: Text(
                        _unreadNotificationCount > 99
                            ? '99+'
                            : '$_unreadNotificationCount',
                      ),
                      child: const Icon(Icons.notifications_outlined),
                    ),
          ),
          IconButton(
            tooltip: 'Refresh assignments'.localized,
            onPressed: _isLoading ? null : _load,
            icon: const Icon(Icons.refresh_rounded),
          ),
          IconButton(
            tooltip: 'Sign out'.localized,
            onPressed: _logout,
            icon: const Icon(Icons.logout_rounded),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.fromLTRB(18, 8, 18, 28),
          children: [
            Text(
              'Hello${displayName == null || displayName.isEmpty ? '' : ', $displayName'}',
              style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                color: colors.foreground,
                fontWeight: FontWeight.w800,
              ),
            ),
            const SizedBox(height: 4),
            Text(
              'Your deliveries and shift status, in one place.',
              style: Theme.of(
                context,
              ).textTheme.bodyMedium?.copyWith(color: colors.mutedForeground),
            ),
            const SizedBox(height: 18),
            _ShiftPanel(
              isOnShift: _isOnShift,
              isLoaded: _shiftLoaded,
              error: _shiftError,
              isUpdating: _isUpdatingShift,
              activeOrderCount: _assignments.length + _returns.length,
              locationError: _locationError,
              locationPermissionPermanentlyDenied:
                  _locationPermissionPermanentlyDenied,
              locationUploadInProgress: _locationUploadInProgress,
              onPressed: _changeShift,
              onRetry: _load,
              onRetryLocation: _retryLocationSharing,
              onOpenLocationSettings: _openLocationSettings,
            ),
            const SizedBox(height: 18),
            Row(
              children: [
                Expanded(
                  child: _CountPanel(
                    label: 'Deliveries',
                    count: _assignments.length,
                    icon: Icons.local_shipping_outlined,
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: _CountPanel(
                    label: 'Returns',
                    count: _returns.length,
                    icon: Icons.assignment_return_outlined,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 24),
            _SectionHeading(title: 'My deliveries', count: _assignments.length),
            const SizedBox(height: 10),
            if (_isLoading)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 28),
                child: Center(child: CircularProgressIndicator()),
              )
            else if (_error != null)
              _ErrorPanel(message: _error!, onRetry: _load)
            else if (_assignments.isEmpty)
              const _EmptyPanel(
                icon: Icons.inbox_outlined,
                title: 'No deliveries assigned',
                subtitle: 'New assignments will appear here.',
              )
            else
              ..._assignments.map(
                (order) => Padding(
                  padding: const EdgeInsets.only(bottom: 10),
                  child: _OrderPanel(
                    order: order,
                    isReturn: false,
                    onTap: () => _showOrderDetails(order, isReturn: false),
                  ),
                ),
              ),
            if (!_isLoading && _error == null) ...[
              const SizedBox(height: 16),
              _SectionHeading(
                title: 'Returns to locker',
                count: _returns.length,
              ),
              const SizedBox(height: 10),
              if (_returns.isEmpty)
                _returnsError != null
                    ? _ErrorPanel(message: _returnsError!, onRetry: _load)
                    : const _EmptyPanel(
                        icon: Icons.assignment_return_outlined,
                        title: 'No returns assigned',
                        subtitle: 'Orders requiring return will show up here.',
                      )
              else
                ..._returns.map(
                  (order) => Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: _OrderPanel(
                      order: order,
                      isReturn: true,
                      onTap: () => _showOrderDetails(order, isReturn: true),
                    ),
                  ),
                ),
            ],
          ],
        ),
      ),
    );
  }
}

class _ShiftPanel extends StatelessWidget {
  const _ShiftPanel({
    required this.isOnShift,
    required this.isLoaded,
    required this.error,
    required this.isUpdating,
    required this.activeOrderCount,
    required this.locationError,
    required this.locationPermissionPermanentlyDenied,
    required this.locationUploadInProgress,
    required this.onPressed,
    required this.onRetry,
    required this.onRetryLocation,
    required this.onOpenLocationSettings,
  });

  final bool isOnShift;
  final bool isLoaded;
  final String? error;
  final bool isUpdating;
  final int activeOrderCount;
  final String? locationError;
  final bool locationPermissionPermanentlyDenied;
  final bool locationUploadInProgress;
  final VoidCallback onPressed;
  final VoidCallback onRetry;
  final VoidCallback onRetryLocation;
  final VoidCallback onOpenLocationSettings;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final canEndShift = !isOnShift || activeOrderCount == 0;
    final shiftReady = isLoaded && error == null;
    final shiftDescription = !isLoaded
        ? 'Loading your current shift status.'
        : error != null
            ? error!
            : isOnShift
                ? activeOrderCount == 0
                    ? 'You can receive delivery assignments.'
                    : 'You have $activeOrderCount active task${activeOrderCount == 1 ? '' : 's'}. Finish them before ending your shift.'
                : 'Start your shift when you are ready to receive work.';
    final shiftButtonLabel = !isLoaded
        ? 'Checking shift...'
        : error != null
            ? 'Retry shift status'
            : isUpdating
                ? 'Updating...'
                : isOnShift
                    ? 'End shift'
                    : 'Start shift';
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: colors.card,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: colors.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                Icons.circle,
                size: 11,
                color: !shiftReady
                    ? colors.mutedForeground
                    : isOnShift
                        ? colors.success
                        : colors.mutedForeground,
              ),
              const SizedBox(width: 8),
              Text(
                !isLoaded
                    ? 'Checking your shift...'
                    : error != null
                        ? 'Shift status unavailable'
                        : isOnShift
                            ? 'You are on shift'
                            : 'You are off shift',
                style: Theme.of(context).textTheme.titleMedium?.copyWith(
                  color: colors.foreground,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ],
          ),
          const SizedBox(height: 5),
          Text(
            shiftDescription,
            style: Theme.of(
              context,
            ).textTheme.bodySmall?.copyWith(color: colors.mutedForeground),
          ),
          if (shiftReady && isOnShift) ...[
            const SizedBox(height: 6),
            Text(
              'Your location is shared while this app is open during your shift to help match nearby orders. It is cleared when you end your shift.',
              style: Theme.of(
                context,
              ).textTheme.bodySmall?.copyWith(color: colors.mutedForeground),
            ),
            if (locationError != null) ...[
              const SizedBox(height: 12),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: colors.muted,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Location sharing failed',
                      style: Theme.of(context).textTheme.labelLarge?.copyWith(
                        color: colors.destructive,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      locationError!,
                      style: Theme.of(
                        context,
                      ).textTheme.bodySmall?.copyWith(color: colors.foreground),
                    ),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        OutlinedButton.icon(
                          onPressed:
                              locationUploadInProgress ? null : onRetryLocation,
                          icon:
                              locationUploadInProgress
                                  ? const SizedBox(
                                    width: 16,
                                    height: 16,
                                    child: CircularProgressIndicator(
                                      strokeWidth: 2,
                                    ),
                                  )
                                  : const Icon(Icons.refresh_rounded),
                          label: Text(
                            locationUploadInProgress
                                ? 'Trying...'
                                : 'Retry location',
                          ),
                        ),
                        if (locationPermissionPermanentlyDenied)
                          TextButton.icon(
                            onPressed: onOpenLocationSettings,
                            icon: const Icon(Icons.settings_outlined),
                            label: const Text('App settings'),
                          ),
                      ],
                    ),
                  ],
                ),
              ),
            ],
          ],
          const SizedBox(height: 14),
          SizedBox(
            width: double.infinity,
            child: FilledButton.icon(
              onPressed: !isLoaded
                  ? null
                  : error != null
                      ? onRetry
                      : isUpdating || !canEndShift
                          ? null
                          : onPressed,
              icon: Icon(
                shiftReady && isOnShift
                    ? Icons.pause_circle_outline
                    : Icons.play_circle_outline,
              ),
              label: Text(shiftButtonLabel),
            ),
          ),
        ],
      ),
    );
  }
}

class _CountPanel extends StatelessWidget {
  const _CountPanel({
    required this.label,
    required this.count,
    required this.icon,
  });

  final String label;
  final int count;
  final IconData icon;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: colors.card,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: colors.border),
      ),
      child: Row(
        children: [
          Icon(icon, color: colors.primary),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '$count',
                  style: Theme.of(
                    context,
                  ).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800),
                ),
                Text(
                  label,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: colors.mutedForeground,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _SectionHeading extends StatelessWidget {
  const _SectionHeading({required this.title, this.count});

  final String title;
  final int? count;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Expanded(
          child: Text(
            title,
            style: Theme.of(
              context,
            ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800),
          ),
        ),
        if (count != null)
          Text(
            '$count',
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
              color: context.colors.mutedForeground,
            ),
          ),
      ],
    );
  }
}

class _OrderPanel extends StatelessWidget {
  const _OrderPanel({
    required this.order,
    required this.isReturn,
    required this.onTap,
  });

  final CourierOrder order;
  final bool isReturn;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Material(
      color: colors.card,
      borderRadius: BorderRadius.circular(14),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(14),
        child: Container(
          padding: const EdgeInsets.all(15),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: colors.border),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      '#${order.shortReference}',
                      style: Theme.of(context).textTheme.titleSmall?.copyWith(
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 9,
                      vertical: 5,
                    ),
                    decoration: BoxDecoration(
                      color:
                          isReturn
                              ? colors.destructive.withValues(alpha: 0.1)
                              : colors.primary.withValues(alpha: 0.1),
                      borderRadius: BorderRadius.circular(99),
                    ),
                    child: Text(
                      isReturn ? 'Return' : _statusLabel(order.status),
                      style: TextStyle(
                        color: isReturn ? colors.destructive : colors.primary,
                        fontSize: 11,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                  const SizedBox(width: 6),
                  Icon(Icons.chevron_right, color: colors.mutedForeground),
                ],
              ),
              const SizedBox(height: 12),
              _OrderInfoRow(
                icon: Icons.storefront_outlined,
                title: order.lockerName ?? 'Locker station not assigned',
                detail:
                    order.lockerAddress ??
                    order.lockerCode ??
                    'Address unavailable',
              ),
              if (order.drawerNumber != null) ...[
                const SizedBox(height: 9),
                _OrderInfoRow(
                  icon: Icons.inventory_2_outlined,
                  title: 'Drawer ${order.drawerNumber}',
                  detail: 'Use the assigned drawer for this order.',
                ),
              ],
              if (order.items.isNotEmpty) ...[
                const SizedBox(height: 10),
                const Divider(height: 1),
                const SizedBox(height: 9),
                ...order.items.map(
                  (item) => Padding(
                    padding: const EdgeInsets.only(bottom: 5),
                    child: Row(
                      children: [
                        Expanded(
                          child: Text(
                            item.name,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: Theme.of(context).textTheme.bodySmall,
                          ),
                        ),
                        Text(
                          '× ${item.quantity}',
                          style: Theme.of(context).textTheme.bodySmall
                              ?.copyWith(color: colors.mutedForeground),
                        ),
                      ],
                    ),
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  String _statusLabel(String status) => switch (status) {
    'awaiting_locker' => 'Awaiting locker',
    'assigned' => 'Assigned',
    'expired' => 'Return required',
    _ => status.replaceAll('_', ' '),
  };
}

class _CourierOrderDetailsSheet extends StatefulWidget {
  const _CourierOrderDetailsSheet({
    required this.order,
    required this.isReturn,
    required this.onCopyAddress,
    required this.onOpenDirections,
    required this.onAdvance,
    required this.service,
  });

  final CourierOrder order;
  final bool isReturn;
  final ValueChanged<String> onCopyAddress;
  final ValueChanged<CourierOrder> onOpenDirections;
  final Future<bool> Function(String orderId, String action) onAdvance;
  final CourierService service;

  @override
  State<_CourierOrderDetailsSheet> createState() =>
      _CourierOrderDetailsSheetState();
}

class _CourierOrderDetailsSheetState extends State<_CourierOrderDetailsSheet> {
  bool _isUpdatingProgress = false;
  String? _depositQrError;

  Future<void> _showDepositQr() async {
    setState(() {
      _isUpdatingProgress = true;
      _depositQrError = null;
    });
    try {
      final result = await widget.service.issueDepositQr(widget.order.publicId);
      if (!mounted) return;
      setState(() => _isUpdatingProgress = false);
      final token = (result['token'] ?? '').toString();
      if (token.isEmpty) {
        throw const ApiException(
          message: 'The server returned an empty deposit QR.',
        );
      }
      await showDialog<void>(
        context: context,
        builder:
            (dialogContext) => Dialog(
              child: SizedBox(
                width: 320,
                child: ConstrainedBox(
                  constraints: BoxConstraints(
                    maxHeight: MediaQuery.sizeOf(dialogContext).height * 0.8,
                  ),
                  child: SingleChildScrollView(
                    padding: const EdgeInsets.fromLTRB(20, 20, 20, 12),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          'Locker deposit QR',
                          style: Theme.of(dialogContext).textTheme.titleLarge,
                          textAlign: TextAlign.center,
                        ),
                        const SizedBox(height: 12),
                        Text(
                          '${result['locker_name']} · ${result['locker_code']}',
                        ),
                        Text('Open drawer ${result['drawer_number']}'),
                        const SizedBox(height: 14),
                        SizedBox.square(
                          dimension: 224,
                          child: QrImageView(
                            data: token,
                            version: QrVersions.auto,
                          ),
                        ),
                        const SizedBox(height: 8),
                        const Text(
                          'This one-time code expires in 5 minutes. Scan it at the assigned locker.',
                          textAlign: TextAlign.center,
                        ),
                        const SizedBox(height: 10),
                        SelectableText(
                          token,
                          textAlign: TextAlign.center,
                          style: Theme.of(dialogContext).textTheme.bodySmall,
                        ),
                        TextButton.icon(
                          onPressed: () async {
                            await Clipboard.setData(ClipboardData(text: token));
                            if (dialogContext.mounted) {
                              ScaffoldMessenger.of(dialogContext).showSnackBar(
                                const SnackBar(
                                  content: Text(
                                    'QR token copied for the locker simulator.',
                                  ),
                                ),
                              );
                            }
                          },
                          icon: const Icon(Icons.copy_rounded),
                          label: const Text('Copy token for simulator'),
                        ),
                        TextButton(
                          onPressed: () => Navigator.of(dialogContext).pop(),
                          child: const Text('Close'),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
      );
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _isUpdatingProgress = false;
        _depositQrError = error.toString().replaceFirst('Exception: ', '');
      });
    }
  }

  Future<void> _confirmProgress(String action) async {
    final isPickup = action == 'picked_up';
    final confirmed = await showDialog<bool>(
      context: context,
      builder:
          (dialogContext) => AlertDialog(
            title: Text(
              isPickup
                  ? 'Confirm package pickup?'
                  : 'Confirm station delivery?',
            ),
            content: Text(
              isPickup
                  ? 'Confirm that you have collected the packages from the listed seller locations and are ready to deliver them to the locker.'
                  : 'Confirm that you placed this package in its assigned station. The customer will be notified.',
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(dialogContext).pop(false),
                child: const Text('Cancel'),
              ),
              FilledButton(
                onPressed: () => Navigator.of(dialogContext).pop(true),
                child: const Text('Confirm'),
              ),
            ],
          ),
    );
    if (confirmed != true || !mounted) return;
    setState(() => _isUpdatingProgress = true);
    await widget.onAdvance(widget.order.publicId, action);
    if (mounted) setState(() => _isUpdatingProgress = false);
  }

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final order = widget.order;
    final isReturn = widget.isReturn;
    final address = order.lockerAddress;

    return DraggableScrollableSheet(
      expand: false,
      initialChildSize: 0.78,
      minChildSize: 0.48,
      maxChildSize: 0.94,
      builder:
          (context, scrollController) => ListView(
            controller: scrollController,
            padding: const EdgeInsets.fromLTRB(20, 12, 20, 28),
            children: [
              Center(
                child: Container(
                  width: 38,
                  height: 4,
                  decoration: BoxDecoration(
                    color: colors.border,
                    borderRadius: BorderRadius.circular(4),
                  ),
                ),
              ),
              const SizedBox(height: 20),
              Row(
                children: [
                  Expanded(
                    child: Text(
                      'Order #${order.shortReference}',
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(
                        color: colors.foreground,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                  _StatusBadge(
                    label:
                        isReturn
                            ? 'Return required'
                            : _statusLabel(order.status),
                    isReturn: isReturn,
                  ),
                ],
              ),
              const SizedBox(height: 22),
              _SectionHeading(
                title: 'Seller pickup route',
                count: order.pickupStops.length,
              ),
              const SizedBox(height: 10),
              if (order.pickupStops.isEmpty)
                const _EmptyPanel(
                  icon: Icons.storefront_outlined,
                  title: 'Seller locations are not available',
                  subtitle:
                      'Ask the admin to add pickup locations to the ordered products.',
                )
              else
                ...order.pickupStops.asMap().entries.map(
                  (entry) => Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: _OrderInfoRow(
                      icon: Icons.storefront_outlined,
                      title: '${entry.key + 1}. ${entry.value.name}',
                      detail: entry.value.address,
                    ),
                  ),
                ),
              const SizedBox(height: 16),
              _SectionHeading(title: 'Locker destination', count: null),
              const SizedBox(height: 10),
              _OrderInfoRow(
                icon: Icons.storefront_outlined,
                title: order.lockerName ?? 'Locker station not assigned',
                detail: order.lockerAddress ?? 'Address unavailable',
              ),
              if (order.lockerCode != null) ...[
                const SizedBox(height: 12),
                _OrderInfoRow(
                  icon: Icons.qr_code_2_rounded,
                  title: 'Station code',
                  detail: order.lockerCode!,
                ),
              ],
              if (order.drawerNumber != null) ...[
                const SizedBox(height: 12),
                _OrderInfoRow(
                  icon: Icons.inventory_2_outlined,
                  title: 'Assigned drawer',
                  detail: 'Drawer ${order.drawerNumber}',
                ),
              ],
              if (order.lockerAddress != null ||
                  (order.lockerLatitude != null &&
                      order.lockerLongitude != null)) ...[
                const SizedBox(height: 14),
                SizedBox(
                  width: double.infinity,
                  child: FilledButton.icon(
                    onPressed: () => widget.onOpenDirections(order),
                    icon: const Icon(Icons.directions_rounded),
                    label: const Text('Open directions'),
                  ),
                ),
              ],
              if (address != null && address.trim().isNotEmpty) ...[
                const SizedBox(height: 8),
                OutlinedButton.icon(
                  onPressed: () => widget.onCopyAddress(address),
                  icon: const Icon(Icons.copy_rounded),
                  label: const Text('Copy locker address'),
                ),
              ],
              const SizedBox(height: 24),
              _SectionHeading(
                title: 'Package contents',
                count: order.items.length,
              ),
              const SizedBox(height: 10),
              if (order.items.isEmpty)
                const _EmptyPanel(
                  icon: Icons.inventory_2_outlined,
                  title: 'No item details available',
                  subtitle:
                      'Refresh the task list to load the latest order data.',
                )
              else
                ...order.items.map(
                  (item) => ListTile(
                    contentPadding: EdgeInsets.zero,
                    leading: CircleAvatar(
                      backgroundColor: colors.primary.withValues(alpha: 0.1),
                      foregroundColor: colors.primary,
                      child: Text('${item.quantity}'),
                    ),
                    title: Text(item.name),
                    subtitle: Text('Parcel size: ${item.sizeLabel}'),
                    trailing: Text('× ${item.quantity}'),
                  ),
                ),
              const SizedBox(height: 22),
              _SectionHeading(title: 'Delivery steps', count: null),
              const SizedBox(height: 12),
              if (order.steps.isNotEmpty)
                for (var i = 0; i < order.steps.length; i++)
                  _CourierTimelineStep(
                    step: order.steps[i],
                    isLast: i == order.steps.length - 1,
                  )
              else ...[
                const _WorkflowStep(
                  title: 'Assigned to you',
                  subtitle: 'This task is in your active delivery list.',
                  isComplete: true,
                ),
                _WorkflowStep(
                  title:
                      isReturn
                          ? 'Return package to the locker'
                          : 'Reach the locker station',
                  subtitle:
                      isReturn
                          ? 'Return the package to the assigned station.'
                          : 'Bring the listed items to the assigned station and drawer.',
                  isComplete: false,
                  isLast: true,
                ),
              ],
              if (!isReturn && order.status == 'assigned') ...[
                const SizedBox(height: 16),
                if (order.courierPickedUpAt == null)
                  FilledButton.icon(
                    onPressed:
                        _isUpdatingProgress
                            ? null
                            : () => _confirmProgress('picked_up'),
                    icon:
                        _isUpdatingProgress
                            ? const SizedBox.square(
                              dimension: 18,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                            : const Icon(Icons.inventory_2_outlined),
                    label: const Text('Confirm package pickup'),
                  )
                else
                  FilledButton.icon(
                    onPressed: _isUpdatingProgress ? null : _showDepositQr,
                    icon:
                        _isUpdatingProgress
                            ? const SizedBox.square(
                              dimension: 18,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                            : const Icon(Icons.qr_code_2_rounded),
                    label: const Text('Show locker deposit QR'),
                  ),
                if (_depositQrError != null) ...[
                  const SizedBox(height: 10),
                  Container(
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: colors.destructive.withValues(alpha: 0.08),
                      borderRadius: BorderRadius.circular(12),
                      border: Border.all(
                        color: colors.destructive.withValues(alpha: 0.3),
                      ),
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Icon(
                          Icons.error_outline_rounded,
                          color: colors.destructive,
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            _depositQrError!,
                            style: TextStyle(color: colors.destructive),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
                const SizedBox(height: 8),
                Text(
                  order.courierPickedUpAt == null
                      ? 'Confirm pickup first. At the station, show this one-time QR to open the reserved drawer.'
                      : 'Scan the one-time QR at the assigned locker. The order becomes ready only after the drawer is closed.',
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: colors.mutedForeground,
                  ),
                ),
              ],
            ],
          ),
    );
  }

  String _statusLabel(String status) => switch (status) {
    'awaiting_locker' => 'Awaiting locker',
    'assigned' => 'Assigned',
    'expired' => 'Return required',
    _ => status.replaceAll('_', ' '),
  };
}

class _StatusBadge extends StatelessWidget {
  const _StatusBadge({required this.label, required this.isReturn});

  final String label;
  final bool isReturn;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final color = isReturn ? colors.destructive : colors.primary;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(99),
      ),
      child: Text(
        label,
        style: TextStyle(
          color: color,
          fontSize: 12,
          fontWeight: FontWeight.w700,
        ),
      ),
    );
  }
}

class _CourierTimelineStep extends StatelessWidget {
  const _CourierTimelineStep({required this.step, required this.isLast});

  final TrackingStep step;
  final bool isLast;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final active = step.isCompleted || step.isCurrent;
    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SizedBox(
            width: 22,
            child: Column(
              children: [
                Icon(
                  step.isCompleted
                      ? Icons.check_circle
                      : step.isCurrent
                      ? Icons.radio_button_checked
                      : Icons.circle_outlined,
                  size: 18,
                  color: active ? colors.primary : colors.mutedForeground,
                ),
                if (!isLast)
                  Expanded(
                    child: Container(
                      width: 2,
                      color: step.isCompleted ? colors.primary : colors.border,
                    ),
                  ),
              ],
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.only(bottom: 16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    step.title,
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      color: colors.foreground,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  if (step.description?.isNotEmpty == true) ...[
                    const SizedBox(height: 3),
                    Text(
                      step.description!,
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        color: colors.mutedForeground,
                      ),
                    ),
                  ],
                  if (step.timestamp != null) ...[
                    const SizedBox(height: 4),
                    Text(
                      DateFormatter.dateTime(step.timestamp),
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        color: colors.mutedForeground,
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _WorkflowStep extends StatelessWidget {
  const _WorkflowStep({
    required this.title,
    required this.subtitle,
    required this.isComplete,
    this.isLast = false,
  });

  final String title;
  final String subtitle;
  final bool isComplete;
  final bool isLast;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SizedBox(
            width: 24,
            child: Column(
              children: [
                Icon(
                  isComplete ? Icons.check_circle : Icons.circle_outlined,
                  size: 18,
                  color: isComplete ? colors.success : colors.mutedForeground,
                ),
                if (!isLast)
                  Expanded(child: Container(width: 1, color: colors.border)),
              ],
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.only(bottom: 16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    title,
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      color: colors.foreground,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 3),
                  Text(
                    subtitle,
                    style: Theme.of(context).textTheme.bodySmall?.copyWith(
                      color: colors.mutedForeground,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _OrderInfoRow extends StatelessWidget {
  const _OrderInfoRow({
    required this.icon,
    required this.title,
    required this.detail,
  });

  final IconData icon;
  final String title;
  final String detail;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, size: 19, color: colors.secondary),
        const SizedBox(width: 9),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                title,
                style: Theme.of(
                  context,
                ).textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 2),
              Text(
                detail,
                style: Theme.of(
                  context,
                ).textTheme.bodySmall?.copyWith(color: colors.mutedForeground),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

class _EmptyPanel extends StatelessWidget {
  const _EmptyPanel({
    required this.icon,
    required this.title,
    required this.subtitle,
  });

  final IconData icon;
  final String title;
  final String subtitle;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 24),
      decoration: BoxDecoration(
        color: colors.card,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: colors.border),
      ),
      child: Column(
        children: [
          Icon(icon, size: 25, color: colors.mutedForeground),
          const SizedBox(height: 8),
          Text(
            title,
            style: Theme.of(
              context,
            ).textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 3),
          Text(
            subtitle,
            textAlign: TextAlign.center,
            style: Theme.of(
              context,
            ).textTheme.bodySmall?.copyWith(color: colors.mutedForeground),
          ),
        ],
      ),
    );
  }
}

class _ErrorPanel extends StatelessWidget {
  const _ErrorPanel({required this.message, required this.onRetry});

  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(15),
      decoration: BoxDecoration(
        color: context.colors.destructive.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(
          color: context.colors.destructive.withValues(alpha: 0.3),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(message, style: TextStyle(color: context.colors.destructive)),
          const SizedBox(height: 8),
          TextButton.icon(
            onPressed: onRetry,
            icon: const Icon(Icons.refresh),
            label: const Text('Try again'),
          ),
        ],
      ),
    );
  }
}
