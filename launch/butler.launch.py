"""Start everything: cafe simulation + Nav2 + RViz + butler node + control panel."""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, TimerAction
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    pkg = get_package_share_directory('butler_robot')
    nav2 = get_package_share_directory('nav2_bringup')
    locations = os.path.join(pkg, 'config', 'locations.yaml')

    world = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(pkg, 'launch', 'cafe_world.launch.py')))

    navigation = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(nav2, 'launch', 'bringup_launch.py')),
        launch_arguments={
            'use_sim_time': 'true',
            'map': os.path.join(pkg, 'maps', 'cafe_map.yaml'),
            'params_file': os.path.join(pkg, 'config', 'nav2_params.yaml'),
        }.items())

    rviz = Node(
        package='rviz2', executable='rviz2',
        arguments=['-d', os.path.join(nav2, 'rviz', 'nav2_default_view.rviz')],
        parameters=[{'use_sim_time': True}],
        condition=IfCondition(LaunchConfiguration('rviz')))

    butler = Node(
        package='butler_robot', executable='butler', output='screen',
        parameters=[locations, {
            'require_confirmation': ParameterValue(
                LaunchConfiguration('require_confirmation'), value_type=bool)}])

    panel = Node(
        package='butler_robot', executable='panel', parameters=[locations],
        condition=IfCondition(LaunchConfiguration('panel')))

    return LaunchDescription([
        DeclareLaunchArgument('require_confirmation', default_value='true',
                              description='false = no waiting at kitchen/tables (test case 1)'),
        DeclareLaunchArgument('rviz', default_value='true', description='open RViz'),
        DeclareLaunchArgument('panel', default_value='true', description='open the control panel'),
        world,
        # Give Gazebo a few seconds to start publishing /clock, /odom and /scan before Nav2
        TimerAction(period=5.0, actions=[navigation, rviz]),
        butler,
        panel,
    ])