import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import AppendEnvironmentVariable, DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration


def generate_launch_description():
    
    pkg_butler = get_package_share_directory('butler_robot')
    pkg_tb3 = get_package_share_directory('turtlebot3_gazebo')
    pkg_gz = get_package_share_directory('ros_gz_sim')

    world = os.path.join(pkg_butler, 'worlds', 'cafe.sdf')

    
    x_pose = LaunchConfiguration('x_pose')
    y_pose = LaunchConfiguration('y_pose')

    return LaunchDescription([
        DeclareLaunchArgument('x_pose', default_value='0.3'),
        DeclareLaunchArgument('y_pose', default_value='2.4'),

        
        AppendEnvironmentVariable('GZ_SIM_RESOURCE_PATH', os.path.join(pkg_tb3, 'models')),

        # 1. Gazebo with the café world  (-r = start running, -v2 = less log spam)
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(pkg_gz, 'launch', 'gz_sim.launch.py')),
            launch_arguments={'gz_args': f'-r -v2 {world}', 'on_exit_shutdown': 'true'}.items()),

        # 2. Robot description + TF tree
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(pkg_tb3, 'launch', 'robot_state_publisher.launch.py')),
            launch_arguments={'use_sim_time': 'true'}.items()),

        # 3. Spawn the robot + ROS<->Gazebo bridge
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(pkg_tb3, 'launch', 'spawn_turtlebot3.launch.py')),
            launch_arguments={'x_pose': x_pose, 'y_pose': y_pose}.items()),
    ])