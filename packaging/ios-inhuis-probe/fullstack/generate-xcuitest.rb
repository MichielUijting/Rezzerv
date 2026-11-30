#!/usr/bin/env ruby
# Add a UI testing target ONLY to the throwaway Capacitor-generated macOS project.
require 'xcodeproj'

raise 'CI-only XCUITest target' unless ENV['GITHUB_ACTIONS'] == 'true' && ENV['RUNNER_OS'] == 'macOS'
project_path = File.expand_path('../ios/App/App.xcodeproj', __dir__)
source_path = File.expand_path('NativeInputUITests.swift', __dir__)
raise 'Generated iOS project missing' unless File.exist?(File.join(project_path, 'project.pbxproj'))
raise 'UI test source missing' unless File.file?(source_path)

project = Xcodeproj::Project.open(project_path)
app = project.targets.find { |target| target.name == 'App' && target.product_type == 'com.apple.product-type.application' }
raise 'Native app target missing' unless app
raise 'Duplicate native test target' if project.targets.any? { |target| target.name == 'InhuisNativeUITests' }

suite = project.new_target(:ui_test_bundle, 'InhuisNativeUITests', :ios, '17.0')
suite.add_dependency(app)
group = project.main_group.new_group('InhuisNativeUITests')
file = group.new_file(source_path)
suite.source_build_phase.add_file_reference(file)
fixture_source = ENV.fetch('IOS_CI_NATIVE_FIXTURE_SOURCE')
raise 'Disposable native fixture source missing' unless File.file?(fixture_source)
suite.source_build_phase.add_file_reference(group.new_file(fixture_source))
suite.build_configurations.each do |config|
  config.build_settings['SWIFT_VERSION'] = '5.0'
  config.build_settings['PRODUCT_BUNDLE_IDENTIFIER'] = 'nl.inhuis.iosprobe.uitests'
  config.build_settings['PRODUCT_NAME'] = '$(TARGET_NAME)'
  config.build_settings['GENERATE_INFOPLIST_FILE'] = 'YES'
  config.build_settings['TARGETED_DEVICE_FAMILY'] = '1'
  config.build_settings['TEST_TARGET_NAME'] = 'App'
  config.build_settings['CODE_SIGNING_ALLOWED'] = 'NO'
end
project.root_object.attributes['TargetAttributes'] ||= {}
project.root_object.attributes['TargetAttributes'][suite.uuid] = {
  'CreatedOnToolsVersion' => '26.0',
  'TestTargetID' => app.uuid,
}
project.save

scheme = Xcodeproj::XCScheme.new
scheme.add_build_target(app)
scheme.set_launch_target(app)
scheme.add_test_target(suite)
scheme.save_as(project.path, 'InhuisNativeUITests', true)
puts 'INHUIS_IOS_NATIVE_XCUITEST_TARGET_GENERATED'
