import 'package:flet/flet.dart';
import 'package:flutter/services.dart';

class Extension extends FletExtension {
  @override
  FletService? createService(Control control) =>
      control.type == 'TaktArrival' ? ArrivalService(control: control) : null;
}

class ArrivalService extends FletService {
  ArrivalService({required super.control});
  static const channel = MethodChannel('com.takt/arrival');

  @override
  void init() {
    super.init();
    control.addInvokeMethodListener(invoke);
  }

  Future<dynamic> invoke(String name, dynamic args) =>
      channel.invokeMethod(name, args);

  @override
  void dispose() {
    control.removeInvokeMethodListener(invoke);
    super.dispose();
  }
}
